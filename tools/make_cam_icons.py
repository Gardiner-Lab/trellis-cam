# The camera web UI's icons, in the style of Trellis Tools' glyphs (Trellis-Tools docs/icon/make_glyphs.py):
# 24x24, round lines about 1.8-2 wide, an outline (brown in Trellis) and one detail (green in Trellis).
# Here the two colours are CSS variables so the icons follow the page: --ic1 (outline) and --ic2 (detail),
# both falling back to currentColor. The page sets them (Trellis brown/green in headings, white on
# primary buttons, the text colour in banners).
#
#   python tools/make_cam_icons.py
#
# writes device/trellis_cam/static/icons.svg (one sprite, <symbol id="i-NAME">, used as
# <svg class="ic" aria-hidden="true"><use href="/static/icons.svg#i-NAME"/></svg>) and the favicon
# device/trellis_cam/static/favicon.svg (in the style of the Trellis tool icons, make_tool_icons.py).
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, '..', 'device', 'trellis_cam', 'static')
B = 'style="stroke:var(--ic1,currentColor)"'                 # outline
G = 'style="stroke:var(--ic2,currentColor)"'                 # detail
GF = 'style="fill:var(--ic2,currentColor)" stroke="none"'    # filled detail
BF = 'style="fill:var(--ic1,currentColor)" stroke="none"'
GL = 'style="fill:var(--ic2,currentColor);stroke:var(--ic2,currentColor)" stroke-width="1"'   # a leaf

GLYPHS = {
    # ---- from Trellis Tools (portal/pages/glyphs), recoloured only
    'camera': f'<path d="M3.5 8.5A1.5 1.5 0 0 1 5 7h2.5l1.5-2.5h6L16.5 7H19a1.5 1.5 0 0 1 1.5 1.5v9.5A1.5 1.5 0 0 1 19 19.5H5A1.5 1.5 0 0 1 3.5 18z" {B} stroke-width="1.8"/>'
              f'<circle cx="12" cy="13" r="3.6" {G} stroke-width="2"/>',
    'image': f'<rect x="3.5" y="5" width="17" height="14" rx="2" {B} stroke-width="1.8"/>'
             f'<path d="M5 17l5-5.5 3.5 3.5 2-2 3.5 4" {G} stroke-width="1.8"/><circle cx="15.5" cy="9" r="1.5" {BF}/>',
    'gear': f'<path d="M12 2.8v2.6M12 18.6v2.6M2.8 12h2.6M18.6 12h2.6M5.5 5.5l1.8 1.8M16.7 16.7l1.8 1.8M5.5 18.5l1.8-1.8M16.7 7.3l1.8-1.8" {B} stroke-width="2"/>'
            f'<circle cx="12" cy="12" r="5.2" {B} stroke-width="1.9"/><circle cx="12" cy="12" r="2" {GF}/>',
    'calendar': f'<rect x="3.5" y="5" width="17" height="15.5" rx="2" {B} stroke-width="1.8"/>'
                f'<path d="M3.5 9.5h17M8 3v4M16 3v4" {B} stroke-width="1.8"/><rect x="13" y="13" width="4" height="4" rx=".8" {GF}/>',
    'alert': f'<circle cx="12" cy="12" r="8.5" {B} stroke-width="1.9"/><path d="M12 7.5v5.5" {G} stroke-width="2.4"/>'
             f'<circle cx="12" cy="16.3" r="1.3" {GF}/>',
    'history': f'<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3" {B} stroke-width="1.9"/><path d="M4 3.5v3.7h3.7" {B} stroke-width="1.9"/>'
               f'<path d="M12 7.5V12l3 2" {G} stroke-width="2"/>',
    'save': f'<path d="M4 14v4.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V14" {B} stroke-width="1.9"/>'
            f'<path d="M12 3.5v11M7.5 10.5l4.5 4.5 4.5-4.5" {G} stroke-width="2"/>',
    'ruler': f'<rect x="2.5" y="8" width="19" height="8" rx="1.5" {B} stroke-width="1.8"/>'
             f'<path d="M6.5 8v3.5M10.5 8v2.5M14.5 8v3.5M18.5 8v2.5" {G} stroke-width="1.6"/>',
    'plant': f'<path d="M4 20.5h16" {B} stroke-width="2"/><path d="M12 20V10" {G} stroke-width="2"/>'
             f'<path d="M12 12C8.5 12.5 5.8 10.6 5.4 6.8 9 6.5 11.6 8.4 12 12z" {GL}/>'
             f'<path d="M12 10c.6-3.4 3.2-5.4 6.8-5.2-.2 3.6-2.6 5.6-6.8 5.2z" {GL}/>',
    'refresh': f'<path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" {B} stroke-width="1.9"/><path d="M20 4v4.6h-4.6" {G} stroke-width="2"/>',
    'steps': f'<path d="M4 6.5l1.6 1.6L8.5 5M4 12.5l1.6 1.6 2.9-3.1M4 18.5l1.6 1.6 2.9-3.1" {G} stroke-width="1.8"/>'
             f'<path d="M11.5 7h8.5M11.5 13h8.5M11.5 19h8.5" {B} stroke-width="1.8"/>',
    'shield': f'<path d="M12 3 19.5 6v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6z" {B} stroke-width="1.9"/>'
              f'<path d="M8.5 12l2.5 2.5 4.5-5" {G} stroke-width="2"/>',
    'label': f'<path d="M3.5 12.2 11.8 4h7.7v7.7l-8.3 8.3a1.4 1.4 0 0 1-2 0l-5.7-5.7a1.4 1.4 0 0 1 0-2z" {B} stroke-width="1.9"/>'
             f'<circle cx="15.6" cy="8" r="1.7" {GF}/>',
    'upload': f'<path d="M4 14v4.5A1.5 1.5 0 0 0 5.5 20h13a1.5 1.5 0 0 0 1.5-1.5V14" {B} stroke-width="1.9"/>'
              f'<path d="M12 15V4M7.5 8.5 12 4l4.5 4.5" {G} stroke-width="2"/>',
    # ---- new for the camera, drawn the same way
    'live': f'<rect x="3" y="7" width="12.5" height="10" rx="2" {B} stroke-width="1.8"/>'
            f'<path d="M15.5 10.5 21 7.5v9l-5.5-3z" {B} stroke-width="1.8"/><circle cx="7.3" cy="12" r="1.7" {GF}/>',
    'status': f'<rect x="3" y="4.5" width="18" height="15" rx="2" {B} stroke-width="1.8"/>'
              f'<path d="M6 12.5h2.5L10 9l2.6 7 1.8-4.8 1.1 1.3H18" {G} stroke-width="1.8"/>',
    'usb': f'<rect x="7" y="9" width="10" height="12" rx="2" {B} stroke-width="1.8"/>'
           f'<path d="M9 9V4.5A1 1 0 0 1 10 3.5h4a1 1 0 0 1 1 1V9" {B} stroke-width="1.6"/>'
           f'<path d="M11 6h.01M13 6h.01" {G} stroke-width="2"/><circle cx="12" cy="16.5" r="1.4" {GF}/>',
    'eject': f'<path d="M12 4.5 5 13h14z" {B} stroke-width="1.9"/><path d="M5.5 18.5h13" {G} stroke-width="2.2"/>',
    'sd': f'<path d="M9 3h7.5A1.5 1.5 0 0 1 18 4.5v15a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 6 19.5V6z" {B} stroke-width="1.8"/>'
          f'<path d="M10 5.5V8M12.5 5.5V8M15 5.5V8" {G} stroke-width="1.6"/>',
    'clock': f'<circle cx="12" cy="12" r="8.5" {B} stroke-width="1.9"/><path d="M12 7.5V12l3 2" {G} stroke-width="2"/>',
    'thermo': f'<path d="M10 13.8V5.5a2 2 0 0 1 4 0v8.3a4 4 0 1 1-4 0z" {B} stroke-width="1.8"/>'
              f'<path d="M12 9v7.5" {G} stroke-width="2"/><circle cx="12" cy="17" r="1.6" {GF}/>',
    'sun': f'<circle cx="12" cy="12" r="4" {GF}/>'
           f'<path d="M12 2.5V5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3l1.7 1.7M17 17l1.7 1.7M5.3 18.7 7 17M17 7l1.7-1.7" {B} stroke-width="1.9"/>',
    'focus': f'<path d="M4 8.5v-3A1.5 1.5 0 0 1 5.5 4h3M15.5 4h3A1.5 1.5 0 0 1 20 5.5v3M20 15.5v3a1.5 1.5 0 0 1-1.5 1.5h-3M8.5 20h-3A1.5 1.5 0 0 1 4 18.5v-3" {B} stroke-width="1.9"/>'
             f'<circle cx="12" cy="12" r="3.2" {G} stroke-width="2"/>',
    'frame': f'<path d="M3.5 9V7A1.5 1.5 0 0 1 5 5.5h2.5M16.5 5.5H19A1.5 1.5 0 0 1 20.5 7v2M20.5 15v2a1.5 1.5 0 0 1-1.5 1.5h-2.5M7.5 18.5H5A1.5 1.5 0 0 1 3.5 17v-2" {B} stroke-width="1.9"/>'
             f'<path d="M12 16.5V12" {G} stroke-width="1.8"/>'
             f'<path d="M12 12.5c-2.4.3-4-.9-4.3-3.4 2.5-.2 4.1 1.1 4.3 3.4z" {GL}/><path d="M12 11c.4-2.3 2-3.6 4.4-3.4-.2 2.4-1.8 3.7-4.4 3.4z" {GL}/>',
    'chart': f'<rect x="3.5" y="3.5" width="17" height="17" rx="2" {B} stroke-width="1.8"/>'
             f'<rect x="6.5" y="6.5" width="4.5" height="4.5" rx=".8" {GF}/><rect x="13" y="13" width="4.5" height="4.5" rx=".8" {BF}/>'
             f'<rect x="13" y="6.5" width="4.5" height="4.5" rx=".8" {B} stroke-width="1.4"/><rect x="6.5" y="13" width="4.5" height="4.5" rx=".8" {B} stroke-width="1.4"/>',
    'grid': f'<rect x="3.5" y="3.5" width="17" height="17" rx="2" {B} stroke-width="1.8"/>'
            f'<path d="M7 7h3.3v3.3H7zM13.7 7H17v3.3h-3.3zM10.3 10.3h3.4v3.4h-3.4zM7 13.7h3.3V17H7zM13.7 13.7H17V17h-3.3z" {GF}/>',
    'lock': f'<path d="M8 10.5V8a4 4 0 0 1 8 0v2.5" {B} stroke-width="1.9"/>'
            f'<rect x="5.5" y="10.5" width="13" height="10" rx="2" {B} stroke-width="1.9"/><path d="M12 14.3v2.6" {G} stroke-width="2.2"/>',
    'pause': f'<circle cx="12" cy="12" r="8.5" {B} stroke-width="1.9"/><path d="M10 9v6M14 9v6" {G} stroke-width="2.2"/>',
    'play': f'<circle cx="12" cy="12" r="8.5" {B} stroke-width="1.9"/><path d="M10.2 8.6 15.6 12l-5.4 3.4z" {GL}/>',
    'wifi': f'<path d="M2.8 9.2a13 13 0 0 1 18.4 0M5.8 12.4a8.7 8.7 0 0 1 12.4 0" {B} stroke-width="1.9"/>'
            f'<path d="M8.8 15.5a4.4 4.4 0 0 1 6.4 0" {G} stroke-width="2"/><circle cx="12" cy="19" r="1.5" {GF}/>',
    'bluetooth': f'<path d="M7 7.5l10 9-5 4.5V3l5 4.5-10 9" {B} stroke-width="1.9"/>'
                 f'<circle cx="4.5" cy="12" r="1.3" {GF}/><circle cx="19.5" cy="12" r="1.3" {GF}/>',
}

sprite = ('<svg xmlns="http://www.w3.org/2000/svg">'
          '<!-- Trellis Cam icons: tools/make_cam_icons.py. Style of Trellis Tools glyphs. -->'
          + ''.join(f'<symbol id="i-{n}" viewBox="0 0 24 24"><g fill="none" stroke-linecap="round" stroke-linejoin="round">{b}</g></symbol>'
                    for n, b in GLYPHS.items())
          + '</svg>\n')

# Favicon: a Trellis tool icon (make_tool_icons.py: 64x64, brown and green, round strokes 4.2 wide,
# a leaf with its vein cut out): a camera with a leaf in its lens.
BROWN, GREEN = '#8b5a2b', '#2f8f46'
LEAF = 'M0 0C3-4.4 9.4-5 12.6 0C9.4 5 3 4.4 0 0Z'
VEIN = 'M1.5 0H10'
tf = 'translate(27.6 39.4) rotate(-40) scale(.95)'
favicon = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="Trellis Cam">\n'
           '  <title>Trellis Cam</title>\n'
           f'  <defs><mask id="veins" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64"><rect width="64" height="64" fill="white"/>'
           f'<path transform="{tf}" d="{VEIN}" stroke="black" stroke-width=".9" stroke-linecap="round"/></mask></defs>\n'
           f'  <path d="M8 24A5 5 0 0 1 13 19H20L24 12H40L44 19H51A5 5 0 0 1 56 24V48A5 5 0 0 1 51 53H13A5 5 0 0 1 8 48Z" fill="none" stroke="{BROWN}" stroke-width="4.2" stroke-linejoin="round"/>'
           f'<circle cx="32" cy="35" r="11" fill="none" stroke="{BROWN}" stroke-width="3"/>'
           f'<circle cx="48" cy="26" r="2.2" fill="{GREEN}"/>'
           f'<g mask="url(#veins)"><path transform="{tf}" d="{LEAF}" fill="{GREEN}"/></g>\n'
           '</svg>\n')

# The same picture as a sprite symbol for the pages' header (the Trellis bar's tool icon), in the
# page's icon colours (--ic1 brown, --ic2 green), so it follows the dark mode:
# <svg class="mark" aria-hidden="true"><use href="/static/icons.svg#i-mark"/></svg>
mark = ('<symbol id="i-mark" viewBox="0 0 64 64">'
        '<mask id="mark-vein" maskUnits="userSpaceOnUse" x="0" y="0" width="64" height="64"><rect width="64" height="64" fill="white"/>'
        f'<path transform="{tf}" d="{VEIN}" stroke="black" stroke-width=".9" stroke-linecap="round"/></mask>'
        '<path d="M8 24A5 5 0 0 1 13 19H20L24 12H40L44 19H51A5 5 0 0 1 56 24V48A5 5 0 0 1 51 53H13A5 5 0 0 1 8 48Z" fill="none" '
        'style="stroke:var(--ic1,currentColor)" stroke-width="4.2" stroke-linejoin="round"/>'
        '<circle cx="32" cy="35" r="11" fill="none" style="stroke:var(--ic1,currentColor)" stroke-width="3"/>'
        '<circle cx="48" cy="26" r="2.2" style="fill:var(--ic2,currentColor)"/>'
        f'<g mask="url(#mark-vein)"><path transform="{tf}" d="{LEAF}" style="fill:var(--ic2,currentColor)"/></g></symbol>')
sprite = sprite.replace('</svg>\n', mark + '</svg>\n')

open(os.path.join(OUT, 'icons.svg'), 'w', encoding='utf8', newline='\n').write(sprite)
open(os.path.join(OUT, 'favicon.svg'), 'w', encoding='utf8', newline='\n').write(favicon)
print(len(GLYPHS), 'icons ->', os.path.normpath(os.path.join(OUT, 'icons.svg')), len(sprite.encode()), 'bytes;',
      'favicon', len(favicon.encode()), 'bytes')
