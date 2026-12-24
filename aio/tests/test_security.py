def test_localhost_host_is_allowed(client):
    r = client.get('/health', headers={'Host': 'localhost:8765'})
    assert r.status_code == 200
    assert r.json() == {'ok': True}


def test_loopback_ip_host_is_allowed(client):
    assert client.get('/health', headers={'Host': '127.0.0.1:8765'}).status_code == 200


def test_foreign_host_is_rejected(client):
    # DNS rebinding: a page on evil.com resolved to 127.0.0.1 still sends Host: evil.com
    assert client.get('/health', headers={'Host': 'evil.com'}).status_code == 403


def test_lookalike_host_is_rejected(client):
    assert client.get('/health', headers={'Host': 'localhost.evil.com'}).status_code == 403


def test_post_from_foreign_origin_is_rejected(client):
    r = client.post('/health', headers={'Host': 'localhost:8765', 'Origin': 'http://evil.com'})
    assert r.status_code == 403


def test_post_from_null_origin_is_rejected(client):
    r = client.post('/health', headers={'Host': 'localhost:8765', 'Origin': 'null'})
    assert r.status_code == 403


def test_post_without_origin_is_allowed(client):
    r = client.post('/health', headers={'Host': '127.0.0.1'})
    assert r.status_code != 403


def test_post_from_local_origin_is_allowed(client):
    r = client.post('/health', headers={'Host': 'localhost:8765', 'Origin': 'http://localhost:8765'})
    assert r.status_code != 403
