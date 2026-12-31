"""Offline coverage of title variants, conflicts, and private file ownership."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_companions as extra
    import shelf_release_match as release
    import shelf_review_ai as ai


def norm(s):
    return re.sub("[\\W_]+", "", s.lower())


class RomanTitleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.meta = SimpleNamespace(norm=norm, short=lambda r: "/".join(r.split("/")[:2]))
        self.sources = SimpleNamespace(
            CACHE=Path(directory.name),
            read=lambda p: json.loads(p.read_bytes()),
            tmdbkey=lambda: "",
        )
        self.tv = {"cn": "紫罗兰永恒花园", "jp": "Violet Evergarden", "al": 10, "route": "tv/10"}
        self.films, self.bg = {}, {}
        for k, title in [(11, "Violet Evergarden Gaiden"), (12, "Violet Evergarden: The Movie")]:
            self.bg[k] = {
                "bg": k,
                "al": k,
                "mal": k + 100,
                "date": "2020-01-01",
                "jp": title,
                "route": f"movie/{k}",
            }
            self.films[k] = {
                "fmt": "MOVIE",
                "links": {10},
                "minutes": 100,
                "date": "2020-01-01",
                "mal": k + 100,
                "titles": [title],
            }
        self.pools = {"private": ("1", set(), {})}
        self.selected = {"1": self.tv}
        self.stem = "[VCB-Studio] Gekijouban Violet Evergarden "
        self.names = [
            self.stem + "[Ma10p_" + suffix + "][x265_flac].mkv"
            for suffix in ("1080p", "2160p_SDR", "2160p_DoVi_P8.1")
        ]
        self.path = "紫罗兰永恒花园/剧场版"

    def attach(self, names):
        found, meta = {}, {}
        extra.attach(
            {"private": {"folders": {self.path: [(n, 500_000_000) for n in names]}}},
            self.pools,
            self.selected,
            self.bg,
            self.films,
            {},
            found,
            meta,
            set(),
            self.meta,
            self.sources,
        )
        return found, meta

    def test_related_movie_across_chain_and_sp_in_same_release(self):
        self.films[11]["links"].add(12)
        self.films[12]["links"] = {11}
        found, _ = self.attach(self.names + [self.stem + "[SP].mkv", self.stem + "[SP01].mkv"])
        self.assertEqual(set(found), {"12"})
        key = found["12"]
        self.assertEqual(key["route"], "movie/12")
        self.assertEqual(
            key["refs"]["private"]["files"],
            {extra.fp(self.path, name, 500_000_000): 1 for name in self.names},
        )

    def test_no_association_by_size_year_or_parent(self):
        bad = [
            self.stem + ending + ".mkv"
            for ending in ["2", "II", "Part 2", "OVA", "SP", "Preview", "Digest", "[2021]"]
        ]
        self.assertFalse(self.attach(bad)[0])
        self.films[12]["titles"] = ["Violet Evergarden"]
        self.bg[12]["jp"] = "Violet Evergarden"
        self.assertFalse(self.attach(self.names)[0])
        pending = {
            ("1", 0, "剧场版待核对"): [
                ("private", self.path, "MOVIE", [(self.stem + "[2020].mkv", 500_000_000)])
            ]
        }
        found = {}
        release.attach(
            pending,
            self.pools,
            self.selected,
            self.bg,
            self.films,
            {},
            found,
            {},
            self.meta,
            self.sources,
        )
        self.assertFalse(found)

    def test_conflicting_romaji_not_resolved_by_elimination(self):
        self.films[11]["titles"] = ["Violet Evergarden Movie"]
        self.assertFalse(self.attach(self.names)[0])

    def test_append_same_verified_route_only(self):
        found, meta = self.attach(self.names[:1])
        pending = {
            ("1", 0, "剧场版待核对"): [
                ("private", self.path, "MOVIE", [(name, 500_000_000) for name in self.names[1:]])
            ]
        }

        def update():
            release.attach(
                pending,
                self.pools,
                self.selected,
                self.bg,
                self.films,
                {},
                found,
                meta,
                self.meta,
                self.sources,
            )
            return len(found["12"]["refs"]["private"]["files"])

        found["12"]["manualConfirmed"] = True
        self.assertEqual(update(), 1)
        found["12"].pop("manualConfirmed")
        found["12"]["route"] = "movie/120"
        self.assertEqual(update(), 1)
        found["12"]["route"] = "movie/12"
        self.assertEqual(update(), 3)

    def test_long_vowels_title_particle_and_ova(self):
        self.assertEqual(
            extra.roman_title("Gekijōban Mahō Shōjo no Tabi: Kita", "MOVIE"),
            extra.roman_title("Mahou ShoujoのTabi The Movie: Kita", "MOVIE"),
        )
        title = "Mahō Shōjo no Tabi: Kita no Mori OVA"
        choices = {42: {"fmt": "OVA", "minutes": 22, "titles": [title]}}

        def match(label):
            return extra.roman_release(
                label + ".mkv", 400_000_000, "OVA", choices, {"mahoshojonotabi"}, norm, ""
            )

        self.assertEqual(match("OVA Mahou Shoujo no Tabi Kita no Mori"), 42)
        self.assertFalse(match("OVA Mahou Shoujo no Tabi Kita Mori"))
        self.assertFalse(match("OVA Mahou Shoujo no Tabi"))
        self.assertFalse(match("OVA Mahou Shoujo no Tabi Mori no Kita"))

    def test_season_matching_needs_complete_explicit_source(self):
        q = {"route": "tv/42/season/2", "al": 98, "mal": 99}
        info = {
            98: {
                "format": "TV",
                "episodes": 2,
                "title": {"romaji": "Mahō Shōjo no Tabi 2nd Season"},
            }
        }

        def match(label="Mahou Shoujo no Tabi Season 2", episodes=(1, 2)):
            files = [
                (f"{label} [{n:02d}][Ma10p_1080p][x265_flac].mkv", 200_000_000) for n in episodes
            ]
            return extra.roman_season(
                {"5": q},
                {"5"},
                "tv/42",
                files,
                2,
                None,
                info,
                lambda s: int(re.search(r"\[(\d+)\]", s)[1]),
            )

        self.assertEqual(match()[0], "5")
        self.assertEqual(match("Mahou Shoujo no Tabi Dai 2 Ki")[0], "5")
        self.assertFalse(match("Mahou Shoujo no Tabi Season 3"))
        self.assertFalse(match("Mahou Shoujo no Tabi Part 2"))
        self.assertFalse(match(episodes=(1, 1)))
        self.assertFalse(match(episodes=(1, 3)))
        q["route"] += "/episode/1"
        self.assertFalse(match())

    def test_ledger_has_priority_and_undo_preserves_evidence(self):
        found, meta = self.attach(self.names)
        file = {
            "code": "private",
            "fp": extra.fp(self.path, self.names[0], 500_000_000),
            "name": self.names[0],
            "path": self.path,
            "size": 500_000_000,
        }
        claimed = {("private", file["fp"])}
        extra.reserve_manual(found, meta, claimed)
        proofs = found["12"]["refs"]["private"]["files"]
        self.assertEqual(len(proofs), 2)
        self.assertNotIn(file["fp"], proofs)
        prior = {
            "reviewEvidence": {
                "case": {"files": [file], "owner": "1", "season": 0, "reason": "剧场版待核对"}
            }
        }
        new = {
            "reviewEvidence": {},
            "reviewStats": {"matched": 0, "raw": 0},
            "review": [],
            "reviewDetails": [],
        }
        snapshots = {"private": {"folders": {self.path: [[self.names[0], 500_000_000]]}}}
        for _ in range(2):
            extra.keep_manual_evidence(new, prior, claimed, snapshots)
        self.assertEqual(len(new["review"]), 1)
        self.assertEqual(new["reviewEvidence"]["case"]["files"], [file])

    def test_advisory_title_cleanup(self):
        rows = [("private", self.path, "MOVIE", [(n, 500_000_000) for n in self.names])]
        self.assertEqual(ai.features(rows)[0], ["violet evergarden"])


if __name__ == "__main__":
    unittest.main()
