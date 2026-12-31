"""Only unresolved, complete snapshots can supply evidence to a manual decision."""

import json
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

with patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "server"), *sys.path]):
    import shelf_review as review
    import shelf_review_ai as ai


class ReviewEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.owner = "21"
        self.key = (self.owner, 0, "OVA 待核对")
        self.rows = {}
        self.size = 500_000_000
        self.path = "private-dir"
        self.code = "private-code"
        self.parent = {self.owner: {"bg": 21, "al": 111, "route": "tv/21", "cn": "山海旅人"}}
        self.al = {"111": {"fmt": "TV"}, "222": {"fmt": "OVA"}}
        self.norm = SimpleNamespace(norm=lambda x: re.sub(r"[\W_]+", "", x.lower()))

    def add(self, *names, key=None):
        self.rows[key or self.key] = [
            (self.code, self.path, "OVA", [(n, self.size) for n in names])
        ]

    def finish(self, partial=False, found=None, options=None, embed=lambda texts: {}):
        original = ai.assist

        def offline(*args, **kwargs):
            return original(*args, **kwargs, embed=embed)

        with patch.object(ai, "assist", offline):
            keys, result = review.finish(
                set(self.rows),
                self.rows,
                set(self.rows) if partial else set(),
                found or {},
                self.parent,
                {},
                self.norm,
                {},
                self.al,
                lambda n: None,
                options,
            )
        stored = json.loads(json.dumps(dict(review=keys, **result)))
        public, _ = review.public(stored)
        self.assertEqual({r["caseId"] for r in public}, set(stored["reviewEvidence"]))
        self.assertNotRegex(
            json.dumps(public), r"private|\.mkv|\.exe|route|aid|tv/|movie/|reviewEvidence"
        )
        return public, stored["reviewEvidence"]

    def test_stable_key_and_existing_proofs(self):
        self.add("Islands OVA01.mkv", "Islands OVA02.mkv")
        public, _ = self.finish()
        key = public[0]["caseId"]
        self.assertRegex(key, r"^[0-9a-f]{24}$")
        self.assertNotEqual(key, review.case_id(("22", *self.key[1:])))
        fp1 = review.extras.fp(self.path, "Islands OVA01.mkv", self.size)
        fp2 = review.extras.fp(self.path, "Islands OVA02.mkv", self.size)
        found = {"22": {"refs": {self.code: {"files": {fp1: 1}}}}}
        public, evidence = self.finish(found=found)
        self.assertEqual(public[0]["caseId"], key)
        self.assertEqual(
            evidence[key]["files"],
            [
                {
                    "fp": fp2,
                    "path": self.path,
                    "name": "Islands OVA02.mkv",
                    "code": self.code,
                    "size": self.size,
                    "episode": 2,
                }
            ],
        )
        found["22"]["refs"][self.code]["files"][fp2] = 2
        self.assertEqual(self.finish(found=found), ([], {}))

    def test_partial_and_metadata_only(self):
        self.add("Islands SP01.mkv")
        public, evidence = self.finish(partial=True, options={})
        item = evidence[public[0]["caseId"]]
        self.assertTrue(item["partial"])
        self.assertEqual([f["name"] for f in item["files"]], ["Islands SP01.mkv"])
        self.assertEqual(item["candidates"], [])
        self.rows = {("", 0, "平台资料冲突"): []}
        public, evidence = self.finish(options={})
        item = evidence[public[0]["caseId"]]
        self.assertFalse(item["partial"])
        self.assertEqual(item["files"], [])

    def test_ownerless_inventory_is_display_only(self):
        for code in ("private-code", "private-backup"):
            review.identity(
                self.rows,
                code,
                {"folders": {self.path: [["Island.mkv", self.size], ["other.txt", 7]]}},
                lambda n: n.endswith(".mkv"),
                lambda n: "TV",
            )
        with patch.object(ai, "prepare") as prepare:
            public, evidence = self.finish(options={})
            prepare.assert_not_called()
        item = evidence[public[0]["caseId"]]
        self.assertEqual(item["owner"], "")
        self.assertEqual(item["candidates"], [])
        self.assertEqual([f["code"] for f in item["files"]], ["private-code", "private-backup"])

    def test_private_choices_keep_anilist_id_and_bangumi_identity(self):
        self.add("Islands Journey OAD01.mkv", "Islands Journey OAD02.mkv")
        bg = {
            57: {
                "bg": 57,
                "al": 222,
                "mal": 302,
                "route": "tv/21/season/0",
                "cn": "山海旅人 番外篇",
            }
        }
        records = {}
        for aid, title in [(222, "Islands Journey"), (223, "The First Flight")]:
            ai.capture(
                records,
                {
                    "id": aid,
                    "idMal": aid + 80,
                    "format": "OVA",
                    "title": {"romaji": title},
                    "status": "FINISHED",
                    "episodes": 2,
                    "startDate": {"year": 2021},
                },
            )
        options = ai.context(
            set(self.rows),
            self.rows,
            self.parent,
            bg,
            self.al,
            {},
            {},
            {111: {222, 223}},
            records,
        )
        public, evidence = self.finish(options=options)
        item = evidence[public[0]["caseId"]]
        first, second = item["candidates"]
        self.assertEqual(first["id"], "57")
        self.assertEqual(first["bg"], 57)
        self.assertEqual(first["al"], 222)
        self.assertEqual(first["mal"], 302)
        self.assertEqual(first["level"], "strong")
        self.assertEqual(first["title"], public[0]["suggestions"][0]["title"])
        self.assertEqual(second["level"], "related")
        self.assertEqual(second["id"], str(review.extras.LOCAL_BASE + 223))
        self.assertEqual(second["mal"], 303)
        self.assertNotIn("bg", second)

    def test_mixed_ai_resolution_does_not_reintroduce_removed_files(self):
        self.add("Island Story OVA01.mkv", "Another Story S00E03.mkv")
        self.add("Other Island OVA02.mkv", key=("23", 0, "OVA 待核对"))

        def duplicate(job, *args):
            return job[0] == "OVA"

        with (
            patch.object(ai, "duplicate", duplicate),
            patch.object(ai, "rank", return_value=([], "")),
        ):
            public, evidence = self.finish(options={}, embed=lambda texts: {"mock": 1})
        self.assertEqual(len(public), 1)
        item = evidence[review.case_id(self.key)]
        self.assertEqual(item["type"], "SPECIAL")
        self.assertEqual(len(item["files"]), 1)
        self.assertEqual(item["files"][0]["episode"], 3)

    def test_archive_and_fractional_episode_are_never_numbered(self):
        self.add("Islands OVA03.exe", "Islands OVA [12.5].mkv")
        _, evidence = self.finish(options={})
        files = evidence[review.case_id(self.key)]["files"]
        self.assertEqual(len(files), 2)
        self.assertTrue(all("episode" not in f for f in files))


if __name__ == "__main__":
    unittest.main()
