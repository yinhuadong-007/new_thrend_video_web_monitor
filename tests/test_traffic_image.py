import io
from PIL import Image
from sitemap_monitor.web import create_app

def test_site_image_upload_roundtrip_and_validation(tmp_path):
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    image = io.BytesIO()
    Image.new('RGB', (20, 10), 'red').save(image, 'PNG')
    image.seek(0)
    response = client.post('/api/sites/1/traffic-image', data={'image': (image, 'chart.png')})
    assert response.status_code == 200
    assert client.get('/api/sites/1/traffic-image').mimetype == 'image/png'
    assert client.post('/api/sites/1/traffic-image', data={'image': (io.BytesIO(b'invalid'), 'bad.png')}).status_code == 400
    assert client.get('/api/sites/1/traffic-image').status_code == 200
    assert client.get('/api/sites/999999/traffic-image').status_code == 404

def test_capture_uses_only_domain_and_keeps_old_image_on_failure(tmp_path, monkeypatch):
    from sitemap_monitor import traffic_image
    app = create_app(tmp_path / 'monitor.db')
    client = app.test_client()
    seen = []
    def capture(domain):
        seen.append(domain)
        out = io.BytesIO()
        Image.new('RGB', (20, 10), 'blue').save(out, 'PNG')
        return out.getvalue()
    monkeypatch.setattr(traffic_image, 'capture_chart', capture)
    assert client.post('/api/sites/1/traffic-image/capture').status_code == 200
    assert seen == ['genematic.ai']
    original = client.get('/api/sites/1/traffic-image').data
    def fail(domain):
        raise ValueError('没有流量图')
    monkeypatch.setattr(traffic_image, 'capture_chart', fail)
    assert client.post('/api/sites/1/traffic-image/capture').status_code == 502
    assert client.get('/api/sites/1/traffic-image').data == original
