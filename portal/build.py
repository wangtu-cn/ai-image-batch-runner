"""Build the public pages and the single ZIP redirect from the pinned release."""
import base64
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent / "skills/ai-image-batch-runner"
VERSION = "1.6.0"
NAME = f"ai-image-batch-runner-v{VERSION}.zip"
SHA = "0565ec7dce6c97b767536804c4790bef4dd6104af53ad42a628b966fab8f49df"
MIRROR = "https://xt-web-sh-59bc75ec-1300704296.cos.ap-shanghai.myqcloud.com"
HOME = "https://image.xingtudeep.cloud"


def build(target):
    html = (HERE / "index.html").read_text(encoding="utf-8")
    guide = (HERE / "install.md").read_text(encoding="utf-8")
    manifest = json.loads((SKILL / "package.json").read_bytes())
    if (manifest["version"] != VERSION or f"{HOME}/install.md" not in html
            or f'href="{NAME}"' not in html or f"{HOME}/skill/{NAME}" not in guide
            or f"v{VERSION}" not in html or f"v{VERSION}" not in guide
            or guide.splitlines().count(SHA) != 1 or MIRROR[8:] not in guide):
        raise ValueError("The guide, page and release must agree")
    script, = re.findall(r"<script>(.*?)</script>", html, re.S)
    digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    page = target / "skill"
    target.mkdir()
    page.mkdir()
    (page / "index.html").write_bytes(html.replace("__SCRIPT_HASH__", digest).encode())
    (target / "install.md").write_bytes(guide.encode())
    shutil.copyfile(HERE / "brand.svg", page / "brand.svg")
    for name in ("07-harbor.jpg", "02-tea.jpg", "01-tide.jpg"):
        relative = "examples/gallery/previews/" + name
        data = (SKILL / relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["files"][relative] or name not in html:
            raise ValueError("Preview does not match release")
        (page / name).write_bytes(data)
    # Deployment maps this exact path, never the rest of the existing site.
    return {"/skill/" + NAME: f"{MIRROR}/ai-image-batch-runner/{SHA}/{NAME}"}


if __name__ == "__main__":
    print(json.dumps(build(Path(sys.argv[1]))))
