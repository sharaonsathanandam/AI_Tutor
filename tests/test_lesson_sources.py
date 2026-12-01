import unittest
from unittest.mock import Mock, patch

from tutor.lesson_sources import extract_lessons, harvest_page, public_url, check_address


class LessonSourceTests(unittest.TestCase):
    def test_only_actual_public_same_site_lesson_links_are_saved(self):
        links = extract_lessons('''
            <a href="/how-to-draw-rabbit#steps">How to draw a bunny</a>
            <a href="/how-to-draw-rabbit">How to draw a bunny</a>
            <a href="/draw-flower"><img alt="Draw a flower" src="flower.png"></a>
            <a href="https://ads.example/draw">Draw advert</a>
            <a href="/about">About us</a><a href="/drawing.pdf">Drawing PDF</a>
            <a href="javascript:run()">Draw a thing</a>
            ''', 'https://lessons.example/how-to-draw-butterfly')
        self.assertEqual([item['url'] for item in links],
                         ['https://lessons.example/how-to-draw-rabbit', 'https://lessons.example/draw-flower'])
        self.assertEqual(links[1]['title'], 'Draw a flower')
        self.assertTrue(all('approved' not in item for item in links))

    def test_scan_is_bounded(self):
        html = ''.join(f'<a href="/draw-{n}">Draw {n}</a>' for n in range(100))
        self.assertEqual(len(extract_lessons(html, 'https://lessons.example/')), 40)

    def test_private_urls_and_private_dns_are_rejected(self):
        for url in ('file:///a', 'https://127.0.0.1/a', 'https://10.0.0.71/a',
                    'https://user:pass@lessons.example/a', 'https://device.local/a'):
            self.assertIsNone(public_url(url))
        with patch('tutor.lesson_sources.socket.getaddrinfo', return_value=[(2, 1, 6, '', ('127.0.0.1', 443))]):
            with self.assertRaises(ValueError): check_address('https://lessons.example/a')

    def test_failed_scan_never_creates_reference_records(self):
        store = Mock()
        with patch('tutor.lesson_sources.scan_page', side_effect=TimeoutError):
            self.assertEqual(harvest_page('https://lessons.example/a', store), 0)
        store.save_reference_links.assert_not_called()
