import pytest
from sitemap_monitor.web import create_app


@pytest.mark.parametrize('path', ['/', '/template-updates', '/template-reports', '/keyword-research', '/site-score-comparison'])
def test_comparison_link_available_on_each_page(tmp_path, path):
    client = create_app(tmp_path / 'monitor.db').test_client()
    response = client.get(path)
    assert response.status_code == 200
    assert 'href="/site-score-comparison"' in response.text
    assert '网站数据对比' in response.text
