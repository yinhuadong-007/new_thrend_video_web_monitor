from sitemap_monitor.service import SitemapMonitor


def test_meme_suffix_is_removed_when_extracting_and_normalizing():
    canonical = SitemapMonitor._canonical_keyword_name
    assert SitemapMonitor._keyword_from_url('https://example.com/template/funny-cat-meme') == 'Funny Cat'
    assert SitemapMonitor._keyword_from_url('https://example.com/template/cat-MEME') == 'Cat'
    assert canonical('Cat Meme', {}) == 'Cat'
    assert canonical('Funny Cat Meme AI Video', {}) == 'Funny Cat'
    assert canonical('Meme', {}) == 'Meme'
    assert canonical('Meme Cat Dance', {}) == 'Meme Cat Dance'
    assert SitemapMonitor._keyword_match_key('Funny Cat Meme') == SitemapMonitor._keyword_match_key('Funny Cat')
