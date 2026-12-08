import json
import re
from urllib.request import Request, urlopen


CURRENT = '2.4.0'
RELEASES = 'https://github.com/PeraTV/PeraGram/releases'
API = 'https://api.github.com/repos/PeraTV/PeraGram/releases?per_page=25'


def parse_version(tag):
    match = re.fullmatch(r'v?(\d+)\.(\d+)\.(\d+)', tag)
    return tuple(map(int, match.groups())) if match else None


def available_release(releases, platform):
    extension = {'windows': '-Windows.zip', 'linux': '_all.deb', 'android': '-Android.apk'}[platform]
    candidates = []
    for release in releases:
        tag = release.get('tag_name', '')
        version = parse_version(tag)
        if release.get('draft') or not version or version <= parse_version(CURRENT):
            continue
        for asset in release.get('assets', ()):
            name, url = asset.get('name', ''), asset.get('browser_download_url', '')
            if name.casefold().endswith(extension.casefold()) and url == f'{RELEASES}/download/{tag}/{name}':
                candidates.append((version, tag, url))
    if candidates:
        _, tag, url = max(candidates)
        return {'version': tag, 'url': url}
    return None


def check_release(platform):
    request = Request(API, headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'PeraGram-Updater'})
    with urlopen(request, timeout=10) as response:
        return available_release(json.load(response), platform)
