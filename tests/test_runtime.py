import contextlib
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import anime_taste
import jf_pull
from jellyfin_auth import authorization

class RuntimeTests(unittest.TestCase):
    def test_concurrent_jobs_have_distinct_device_ids(self):
        headers=[authorization('weekly'),authorization('watch'),authorization('weekly'),anime_taste.AUTH,jf_pull.AUTH]
        ids=[re.search(r'DeviceId="([^"]+)"',h).group(1) for h in headers]
        self.assertEqual(len(set(ids)),len(ids))

    def test_one_job_reuses_auth_header(self):
        cfg={'taste_source':{'jellyfin':{'url':'https://example.invalid'}}}
        class Response:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self): return b'{}'
        with patch.object(anime_taste.urllib.request,'urlopen',return_value=Response()) as request:
            anime_taste.jf_req(cfg,'/auth',body={},method='POST')
            anime_taste.jf_req(cfg,'/items',token='test')
        headers=[c.args[0].get_header('X-emby-authorization') for c in request.call_args_list]
        self.assertEqual(headers,[anime_taste.AUTH]*2)

    def test_catalogs_align_and_have_no_private_state(self):
        raw=json.loads((ROOT/'catalog/catalog.json').read_text(encoding='utf-8'))
        enriched=json.loads((ROOT/'catalog/catalog_enriched.json').read_text(encoding='utf-8'))
        self.assertEqual(len(raw),2435)
        self.assertEqual([(x['name'],x['link']) for x in raw],[(x['name'],x['link']) for x in enriched])
        self.assertEqual(len({x['link'] for x in enriched}),2435)
        for item in enriched:
            self.assertTrue(item['link'].startswith('https://pan.quark.cn/s/'))
            self.assertFalse(set(item)&{'cookie','password','watched','played','user_id','pushed','blocked'})

    def test_fallback_provenance_is_not_fine_tag_claim(self):
        data=json.loads((ROOT/'catalog/catalog_enriched.json').read_text(encoding='utf-8'))
        fallback=[e for e in data if e.get('al_source')=='tmdb_genres_fallback_20261012']
        self.assertEqual(len(fallback),13)
        self.assertTrue(all(e.get('al_confident') is False for e in fallback))
        self.assertEqual(sum(bool(e.get('poster')) for e in data),2432)
        self.assertEqual(sum(bool(e.get('al_tags')) for e in data),2418)

if __name__=='__main__': unittest.main()
