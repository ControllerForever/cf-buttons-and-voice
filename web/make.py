"""python web/make.py - web/page.html + the Android app's icons -> cf_webpage.py (what cf_web serves)."""
import base64, io, json, runpy, sys
from pathlib import Path
from PIL import Image, ImageDraw
HERE = Path(__file__).resolve().parent
app = runpy.run_path(str(HERE.parent / 'phone/icons.py'))
names = 'mic grid type close send own invite trade inspect follow duel ready roll dismount afk dnd time bags map character spellbook talents quests friends guild closeall shot'.split()
page = (HERE / 'page.html').read_text('utf-8')
for slot, data in (('ICONS', {n: app['I'][n] for n in names}), ('MARKS', app['M'])):
    assert page.count(f'/*{slot}*/{{}}') == 1
    page = page.replace(f'/*{slot}*/{{}}', json.dumps(data, separators=(',', ':')))
# the Home Screen icon: square, full bleed (iOS rounds it itself)
n = 720; im = Image.new('RGB', (n, n)); d = ImageDraw.Draw(im)
for y in range(n):
    t = y / n; d.line([(0, y), (n, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip((38, 62, 110), (15, 19, 32))))
g = (227, 190, 114); w = 40
d.rounded_rectangle((280, 130, 440, 410), 80, fill=g)
d.arc((200, 210, 520, 530), 0, 180, fill=g, width=w); d.line((360, 510, 360, 600), fill=g, width=w); d.line((270, 600, 450, 600), fill=g, width=w)
for x, y in ((220, 370), (500, 370)): d.ellipse((x - 20, y - 20, x + 20, y + 20), fill=g)
for x in (270, 450): d.ellipse((x - 20, 580, x + 20, 620), fill=g)
out = io.BytesIO(); im.resize((180, 180), Image.LANCZOS).save(out, 'PNG', optimize=True)
b64 = base64.b64encode(out.getvalue()).decode()
rows = '\n'.join(f'    "{b64[i:i + 110]}"' for i in range(0, len(b64), 110))
(HERE.parent / 'cf_webpage.py').write_text(f'"""Made by web/make.py from web/page.html: change that one, not this."""\nimport base64\n\nPAGE = {json.dumps(page)}\nICON = base64.b64decode(\n{rows})\n', 'utf-8', newline='\n')
print(len(page) // 1024, 'KB page,', len(out.getvalue()) // 1024, 'KB icon')
