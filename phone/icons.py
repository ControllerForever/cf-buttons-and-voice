"""python phone/icons.py - writes app/res/drawable/i_*.xml. 24 x 24, one line weight, drawn for this app."""
from pathlib import Path
OUT = Path(__file__).resolve().parent / 'app/res/drawable'
def dot(x, y, r): return f'M{x-r},{y}a{r},{r} 0 1 0 {2*r},0a{r},{r} 0 1 0 {-2*r},0z'
def box(x, y, w, h, r): return f'M{x+r},{y}h{w-2*r}a{r},{r} 0 0 1 {r},{r}v{h-2*r}a{r},{r} 0 0 1 {-r},{r}h{-(w-2*r)}a{r},{r} 0 0 1 {-r},{-r}v{-(h-2*r)}a{r},{r} 0 0 1 {r},{-r}z'
# name: (lines, filled parts)
I = {
 'mic': (box(9, 2.5, 6, 11.5, 3) + 'M5.5,11v0.5a6.5,6.5 0 0 0 13,0V11M12,18v3.5M8.5,21.5h7', ''),
 'grid': (box(3.5, 3.5, 7, 7, 2) + box(13.5, 3.5, 7, 7, 2) + box(3.5, 13.5, 7, 7, 2) + box(13.5, 13.5, 7, 7, 2), ''),
 'type': (box(2.5, 5, 19, 14, 3) + 'M7,15h10', dot(7, 9.5, 1) + dot(10.4, 9.5, 1) + dot(13.7, 9.5, 1) + dot(17, 9.5, 1)),
 'gear': ('M4,7h9M19,7h1M4,17h1M11,17h9' + dot(16, 7, 2.6) + dot(8, 17, 2.6), ''),
 'back': ('M19,12H5M11,5.5L4.5,12L11,18.5', ''), 'close': ('M6,6L18,18M18,6L6,18', ''), 'check': ('M4.5,12.5L9.5,17.5L19.5,7', ''),
 'star': ('M12,3.2l2.7,5.6l6.1,0.8l-4.5,4.3l1.1,6.1l-5.4,-3l-5.4,3l1.1,-6.1l-4.5,-4.3l6.1,-0.8z', ''),
 'starred': ('', 'M12,2.8l2.8,5.8l6.4,0.8l-4.7,4.5l1.2,6.4l-5.7,-3.1l-5.7,3.1l1.2,-6.4l-4.7,-4.5l6.4,-0.8z'),
 'send': ('M20.5,3.5L10.5,13.5M20.5,3.5L14.2,20.5L10.5,13.5L3.5,9.8z', ''),
 'phone': (box(6.5, 2, 11, 20, 2.5) + 'M10.8,18.7h2.4', ''), 'pc': (box(2.5, 3.5, 19, 13, 2) + 'M12,16.5v4M8,20.5h8', ''),
 'help': (dot(12, 12, 9) + 'M9.3,9.3a2.8,2.8 0 1 1 3.9,2.6c-0.8,0.4 -1.2,0.9 -1.2,1.8', dot(12, 16.8, 1.1)),
 'plus': ('M12,5v14M5,12h14', ''),
 # your target
 'invite': (dot(9.5, 7.5, 3.7) + 'M2.8,20a6.7,6.7 0 0 1 13.4,0M19,8v6M16,11h6', ''),
 'trade': ('M4,8.5h15M15.2,4.5l4,4l-4,4M20,15.5H5M8.8,11.5l-4,4l4,4', ''),
 'inspect': (dot(10.5, 10.5, 6.8) + 'M15.6,15.6L21,21', ''),
 'follow': ('M12,3v0M4,12a8,8 0 0 1 8,-8h7M15.5,0.8l3.5,3.2l-3.5,3.2' + dot(6, 18, 2.8), ''),
 'duel': ('M4,4l11,11M20,4L9,15M12.8,17.2l4.4,-4.4M6.8,12.8l4.4,4.4M16,16l4,4M8,16l-4,4M4,4v3M4,4h3M20,4v3M20,4h-3', ''),
 # group, you
 'ready': (dot(12, 12, 9) + 'M7.8,12.4l3,3l5.4,-6', ''),
 'roll': (box(3.5, 3.5, 17, 17, 4), dot(8.2, 8.2, 1.4) + dot(15.8, 8.2, 1.4) + dot(12, 12, 1.4) + dot(8.2, 15.8, 1.4) + dot(15.8, 15.8, 1.4)),
 'dismount': ('M12,3v11M7.5,9.8L12,14.3l4.5,-4.5M4,20.5h16', ''),
 'afk': ('M20,14.6A8.6,8.6 0 1 1 9.4,4a6.9,6.9 0 0 0 10.6,10.6z', ''), 'dnd': (dot(12, 12, 9) + 'M7.5,12h9', ''),
 'time': (dot(12, 12, 9) + 'M12,6.8V12l3.6,2.2', ''),
 # windows
 'bags': ('M5,9.5h14l1.2,9a2.2,2.2 0 0 1 -2.2,2.5H6a2.2,2.2 0 0 1 -2.2,-2.5zM8.2,9.5V7a3.8,3.8 0 0 1 7.6,0v2.5M9.5,14h5', ''),
 'map': ('M3,6.2l6,-2.4l6,2.4l6,-2.4v14l-6,2.4l-6,-2.4l-6,2.4zM9,3.8v14M15,6.2v14', ''),
 'character': (dot(12, 7.5, 4) + 'M4.3,21a7.7,7.7 0 0 1 15.4,0', ''),
 'spellbook': ('M12,6.2C10,4.6 6.8,4 3,4.3v14c3.8,-0.3 7,0.3 9,1.9c2,-1.6 5.2,-2.2 9,-1.9v-14c-3.8,-0.3 -7,0.3 -9,1.9zM12,6.2v14', ''),
 'talents': ('M12,7.6v3.4M12,11H6v3.4M12,11h6v3.4' + dot(12, 5, 2.6) + dot(6, 17, 2.6) + dot(18, 17, 2.6), ''),
 'quests': ('M7,3h11.5v15a3,3 0 0 1 -3,3H5.5a2.7,2.7 0 0 0 2.7,-2.7V5.5A2.4,2.4 0 0 0 5.8,3a2.4,2.4 0 0 0 -2.4,2.5V8h4.8M12,8h3M12,12h3', ''),
 'friends': (dot(8.8, 8, 3.5) + 'M2.3,20a6.5,6.5 0 0 1 13,0M15.5,4.8a3.5,3.5 0 0 1 0,6.4M18,14.4a6.5,6.5 0 0 1 3.7,5.6', ''),
 'guild': ('M12,2.8l8,2.7v6c0,4.8 -3.3,8 -8,9.7c-4.7,-1.7 -8,-4.9 -8,-9.7v-6zM12,7.5v8M8.5,11h7', ''),
 'closeall': (box(3.5, 3.5, 17, 17, 4) + 'M9,9l6,6M15,9l-6,6', ''),
 'shot': ('M4.5,7h3l1.7,-2.6h5.6L16.5,7h3a2,2 0 0 1 2,2v9a2,2 0 0 1 -2,2h-15a2,2 0 0 1 -2,-2V9a2,2 0 0 1 2,-2z' + dot(12, 13, 3.6), ''),
 'own': ('M13,2.5L4.5,13.5H11L10,21.5L19,10H12.6z', ''),
}
def xml(line, fill):
    s = '<vector xmlns:android="http://schemas.android.com/apk/res/android" android:width="24dp" android:height="24dp" android:viewportWidth="24" android:viewportHeight="24">\n'
    if line: s += f'  <path android:pathData="{line}" android:strokeColor="#fff" android:strokeWidth="1.8" android:strokeLineCap="round" android:strokeLineJoin="round"/>\n'
    if fill: s += f'  <path android:pathData="{fill}" android:fillColor="#fff"/>\n'
    return s + '</vector>\n'
OUT.mkdir(parents=True, exist_ok=True)
for n, (l, f) in I.items(): (OUT / f'i_{n}.xml').write_text(xml(l, f), 'utf-8', newline='\n')
# target marks: (light, dark, shape)
M = {
 'star': ('#FFF08A', '#E8B400', 'M12,2.2l2.9,6.2l6.8,0.8l-5,4.7l1.3,6.7l-6,-3.3l-6,3.3l1.3,-6.7l-5,-4.7l6.8,-0.8z'),
 'circle': ('#FFC37A', '#EE7410', dot(12, 12, 9.2) + dot(12, 12, 4.2)), 'diamond': ('#E7A6FF', '#9B2FE0', 'M12,1.8L20.2,12L12,22.2L3.8,12z'),
 'triangle': ('#9DF5A9', '#1FA83F', 'M12,3L22,20.4H2z'), 'moon': ('#E8F1FF', '#8FB0E8', 'M21,14.8A9.6,9.6 0 1 1 9.2,3a7.8,7.8 0 0 0 11.8,11.8z'),
 'square': ('#8FD0FF', '#1B78DD', box(3.2, 3.2, 17.6, 17.6, 2.4)),
 'cross': ('#FF9A8F', '#D92B23', 'M6.6,2.6L12,8l5.4,-5.4l4,4L16,12l5.4,5.4l-4,4L12,16l-5.4,5.4l-4,-4L8,12L2.6,6.6z'),
 'skull': ('#FFFFFF', '#B9C2CF', 'M12,2C6.6,2 2.8,5.7 2.8,10.6c0,2.9 1.3,5 3.2,6.4v3.2a1.6,1.6 0 0 0 1.6,1.6h8.8a1.6,1.6 0 0 0 1.6,-1.6v-3.2c1.9,-1.4 3.2,-3.5 3.2,-6.4C21.2,5.7 17.4,2 12,2z'
           + dot(8.3, 11, 2.3) + dot(15.7, 11, 2.3) + 'M12,13.6l1.5,2.7h-3z'),
}
for n, (a, b, d) in M.items():
    (OUT / f'm_{n}.xml').write_text(f'''<vector xmlns:android="http://schemas.android.com/apk/res/android" xmlns:aapt="http://schemas.android.com/aapt" android:width="24dp" android:height="24dp" android:viewportWidth="24" android:viewportHeight="24">
  <path android:pathData="{d}" android:fillType="evenOdd"><aapt:attr name="android:fillColor"><gradient android:startX="8" android:startY="2" android:endX="16" android:endY="22" android:startColor="{a}" android:endColor="{b}"/></aapt:attr></path>
</vector>
''', 'utf-8', newline='\n')
(OUT / 'm_clear.xml').write_text(xml(dot(12, 12, 9) + 'M5.8,18.2L18.2,5.8', ''), 'utf-8', newline='\n')
# the app's icon: gold microphone and sound on ink (108 x 108, the middle 66 always shows)
(OUT / 'icon_back.xml').write_text('''<vector xmlns:android="http://schemas.android.com/apk/res/android" xmlns:aapt="http://schemas.android.com/aapt" android:width="108dp" android:height="108dp" android:viewportWidth="108" android:viewportHeight="108">
  <path android:pathData="M0,0h108v108h-108z"><aapt:attr name="android:fillColor"><gradient android:type="radial" android:centerX="54" android:centerY="46" android:gradientRadius="66" android:startColor="#FF24436B" android:endColor="#FF0C1018"/></aapt:attr></path>
</vector>
''', 'utf-8', newline='\n')
mic = 'M54,30a9,9 0 0 1 9,9v13a9,9 0 0 1 -18,0v-13a9,9 0 0 1 9,-9z'; stand = 'M39,50v2a15,15 0 0 0 30,0v-2M54,67v9M46,76h16'; waves = 'M31,44v14M24.5,48v6M77,44v14M83.5,48v6'
def fore(gold=True):
    g = '<aapt:attr name="android:%s"><gradient android:startX="46" android:startY="30" android:endX="62" android:endY="76" android:startColor="#FFFFE7A6" android:endColor="#FFD29A35"/></aapt:attr>'
    fill = f'>{g % "fillColor"}</path>' if gold else ' android:fillColor="#fff"/>'
    line = f'>{g % "strokeColor"}</path>' if gold else ' android:strokeColor="#fff"/>'
    blue = '#FF6CBAFF' if gold else '#fff'
    return f'''<vector xmlns:android="http://schemas.android.com/apk/res/android" xmlns:aapt="http://schemas.android.com/aapt" android:width="108dp" android:height="108dp" android:viewportWidth="108" android:viewportHeight="108">
  <path android:pathData="{mic}"{fill}
  <path android:pathData="{stand}" android:strokeWidth="4.2" android:strokeLineCap="round"{line}
  <path android:pathData="{waves}" android:strokeColor="{blue}" android:strokeWidth="4.2" android:strokeLineCap="round"/>
</vector>
'''
(OUT / 'icon_fore.xml').write_text(fore(), 'utf-8', newline='\n'); (OUT / 'icon_mono.xml').write_text(fore(False), 'utf-8', newline='\n')
print(len(list(OUT.glob('*.xml'))), 'files')
