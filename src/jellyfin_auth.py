"""Keep concurrent Jellyfin logins from invalidating each other's tokens."""
import uuid


def authorization(device):
    # Each caller creates this once and reuses it for authentication and requests.
    # A constant DeviceId makes overlapping jobs revoke the older login token.
    device_id = 'anime-taste-' + uuid.uuid4().hex
    return ('MediaBrowser Client="anime-taste", Device="%s", DeviceId="%s", '
            'Version="1.0"') % (device, device_id)
