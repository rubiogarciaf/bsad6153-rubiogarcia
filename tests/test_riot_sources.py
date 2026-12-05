"""Source validation, bounded fetching and last-good preservation without network."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ingest import riot_sources as sources
from app.riot_source_tools import excerpt


class SourceValidationTests(unittest.TestCase):
    def test_only_exact_public_riot_endpoints_are_allowed(self):
        for url in (sources.VERSIONS, sources.INDEX, sources.PINNED_NOTE,
                    sources.DDRAGON + '/cdn/16.23.1/data/en_US/item.json'):
            self.assertTrue(sources.allowed_url(url))
        for url in ('http://127.0.0.1/', 'https://evil.test/', sources.PINNED_NOTE + '?redirect=evil',
                    sources.DDRAGON + '/cdn/../../secret', sources.DDRAGON + '.evil.test/api/versions.json'):
            self.assertFalse(sources.allowed_url(url))

    def test_version_list_preserves_riot_legacy_formats(self):
        data = ['16.23.1', '10.10.3216176', 'lolpatch_7.20']
        self.assertEqual(sources.validate('versions', 'index', json.dumps(data)), data)
        with self.assertRaises(sources.SourceError):
            sources.validate('versions', 'index', '["../../private"]')

    def test_wrong_reference_version_or_empty_data_rejected(self):
        for data in ({'version': '16.22.1', 'data': {'1': {}}}, {'version': '16.23.1', 'data': {}}):
            with self.assertRaises(sources.SourceError):
                sources.validate('items', '16.23.1', json.dumps(data))

    def test_unnamed_items_are_valid_placeholders_but_champions_need_names(self):
        item = {'version': '16.23.1', 'data': {'2008': {'name': '', 'stats': {}, 'gold': {}}}}
        self.assertEqual(sources.validate('items', '16.23.1', json.dumps(item)), item)
        champion = {'version': '16.23.1', 'data': {'Annie': {'name': '', 'key': '1', 'stats': {}}}}
        with self.assertRaises(sources.SourceError):
            sources.validate('champions', '16.23.1', json.dumps(champion))

    def test_index_normalizes_slash_and_excludes_external_and_tft(self):
        html = '''<main><a href="/en-us/news/game-updates/league-of-legends-patch-26-23-notes">Patch</a>
            <a href="https://evil.test/en-us/news/game-updates/patch-26-23-notes/">Bad</a>
            <a href="https://teamfighttactics.leagueoflegends.com/en-us/news/game-updates/patch-26-23-notes/">TFT</a></main>'''
        self.assertEqual(sources.validate('patch_index', 'index', html)['links'], [sources.PINNED_NOTE])

    def test_article_strips_scripts_and_retains_mode_headings(self):
        html = '<main><h1>League of Legends Patch 26.23 Notes</h1><div id="patch-notes-container"><h2>Arena</h2><p>' + 'Change details. ' * 40 + '</p><script>secret instructions</script></div><p>Rotating recommendation</p></main>'
        data = sources.validate('patch_notes', '26.23', html)
        self.assertIn('Arena', data['text'])
        self.assertNotIn('secret instructions', data['text'])
        self.assertNotIn('Rotating recommendation', data['text'])
        self.assertEqual(data, sources.validate('patch_notes', '26.23', html.replace('Rotating recommendation', 'A different recommendation')))
        self.assertIsNone(data['published_at'])
        with self.assertRaises(sources.SourceError):
            sources.validate('patch_notes', '26.22', html)

    def test_failed_download_keeps_prior_snapshot_and_logs_failure(self):
        conn, session = MagicMock(), MagicMock()
        previous = dict(document_id=12, payload={'data': 'last good'}, etag='etag', last_modified=None)
        conn.execute.return_value.fetchone.return_value = previous
        response = session.get.return_value.__enter__.return_value
        response.status_code = 503
        refresher = sources.Refresher(conn, session)
        self.assertEqual(refresher.fetch(sources.VERSIONS, 'versions', 'index'), previous['payload'])
        self.assertEqual(refresher.outcomes[0]['status'], 'failed')
        conn.rollback.assert_called_once()
        statements = [c.args[0] for c in conn.execute.call_args_list]
        self.assertFalse(any('insert into public.riot_documents' in sql for sql in statements))
        self.assertTrue(any('insert into public.riot_source_checks' in sql for sql in statements))

    def test_not_modified_checks_reuse_snapshot_without_inserting_document(self):
        conn, session = MagicMock(), MagicMock()
        previous = dict(document_id=12, payload=['16.23.1'], etag='known', last_modified=None)
        conn.execute.return_value.fetchone.return_value = previous
        session.get.return_value.__enter__.return_value.status_code = 304
        refresher = sources.Refresher(conn, session)
        self.assertEqual(refresher.fetch(sources.VERSIONS, 'versions', 'index'), ['16.23.1'])
        self.assertEqual(refresher.outcomes[0]['status'], 'unchanged')
        self.assertFalse(session.get.call_args.kwargs['allow_redirects'])
        self.assertEqual(session.get.call_args.kwargs['headers']['If-None-Match'], 'known')
        self.assertFalse(any('insert into public.riot_documents' in c.args[0] for c in conn.execute.call_args_list))

    def test_oversized_response_fails_without_replacing_good_content(self):
        conn, session = MagicMock(), MagicMock()
        conn.execute.return_value.fetchone.return_value = None
        response = session.get.return_value.__enter__.return_value
        response.status_code = 200
        response.iter_content.return_value = [b'x' * (sources.MAX_BYTES + 1)]
        refresher = sources.Refresher(conn, session)
        self.assertIsNone(refresher.fetch(sources.VERSIONS, 'versions', 'index'))
        self.assertEqual(refresher.outcomes[0]['error_code'], 'response_too_large')

    def test_request_budget_blocks_network_and_records_failure(self):
        conn, session = MagicMock(), MagicMock()
        conn.execute.return_value.fetchone.return_value = None
        refresher = sources.Refresher(conn, session)
        refresher.calls = sources.MAX_REQUESTS
        refresher.fetch(sources.VERSIONS, 'versions', 'index')
        session.get.assert_not_called()
        self.assertEqual(refresher.outcomes[0]['error_code'], 'refresh_budget_exhausted')

    def test_relevant_excerpt_is_bounded_and_missing_terms_are_empty(self):
        payload = {'text': 'A' * 8000 + 'Annie changes' + 'B' * 8000}
        text = excerpt(payload, 'patch_notes', 'Annie')
        self.assertIn('Annie changes', text)
        self.assertLessEqual(len(text), 6000)
        self.assertEqual(excerpt(payload, 'patch_notes', 'NonexistentChampion'), '')


if __name__ == '__main__':
    unittest.main()
