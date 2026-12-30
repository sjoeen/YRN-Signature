#!/usr/bin/python3
"""Build Prism, an Xcursor and scalable KWin pointer theme for one user."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QImage

NAME = 'Ion-Prism'
INDEX = '[Icon Theme]\nName=Prism\nComment=Faceted lavender cursors\nInherits=breeze_cursors\n'
LEGACY_INDEX = '[Icon Theme]\nName=Ion Prism\nComment=Faceted lavender cursors for Ion\nInherits=breeze_cursors\n'
ROOT = Path(__file__).resolve().parent
BEFORE = ROOT / 'backups' / 'prism-before.json'
# libXcursor on this Kubuntu installation searches ~/.icons before /usr/share/icons.
DEST = Path.home() / '.icons' / NAME
CONFIG = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home()/'.config')/'kcminputrc'
SIZES = (16, 18, 20, 22, 24, 28, 30, 32, 36, 40, 42, 48, 54, 60, 64, 72, 80, 96)
LILAC, EDGE, SHADOW, LIGHT = '#c9a9ff', '#26193d', '#7153af', '#f5e8ff'


def path(d, fill=LILAC, stroke=EDGE, width=1.6):
    return (f'<path d="{d}" stroke="{stroke}" fill="{fill}" stroke-width="{width}" '
            'stroke-linejoin="round" stroke-linecap="round"/>')


def circle(x, y, r, fill=LILAC, edge=EDGE, w=1.6):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{edge}" stroke-width="{w}"/>'


def transform(op, contents):
    return f'<g transform="{op}">{contents}</g>'


def artwork():
    # Four paths and hot spots from the E5 design, in 32-unit coordinates.
    arrow = (path('M2 2L5 28L13 19L26 16Z') + path('M4 5L13 18L6 25Z', SHADOW, 'none')
             + path('M4 5L21 15L13 17Z', LIGHT, 'none'))
    hand = path('M10 15V5Q13 0 16 5V13Q19 9 21 14Q25 11 26 16Q30 14 29 21L25 30H12L3 18Q2 13 6 15L10 19Z')
    text = path('M9 3H23V7H18V25H23V29H9V25H14V7H9Z')
    size = path('M1 16L9 8V14H23V8L31 16L23 24V18H9V24Z')
    def add(names, body, hot=(16,16)):
        yield names.split(), ([body] if isinstance(body,str) else body), hot
    yield from add('default left_ptr top_left_arrow arrow wayland-cursor center_ptr', arrow, (3,3))
    yield from add('right_ptr', transform('translate(32 0) scale(-1 1)', arrow), (29,3))
    yield from add('pointer pointing_hand hand1 hand2 hand 9d800788f1b08800ae810202380a0822 e29285e634086352946a0e7090d73106', hand, (13,4))
    yield from add('text ibeam xterm', text)
    yield from add('vertical-text', transform('rotate(90 16 16)',text))
    for names,angle in [
            ('size_hor size-hor h_double_arrow sb_h_double_arrow ew-resize left_side right_side e-resize w-resize col-resize split_h',0),
            ('size_ver size-ver v_double_arrow sb_v_double_arrow ns-resize top_side bottom_side n-resize s-resize row-resize split_v 00008160000006810000408080010102',90),
            ('size_fdiag size-fdiag nwse-resize top_left_corner bottom_right_corner nw-resize se-resize',45),
            ('size_bdiag size-bdiag nesw-resize top_right_corner bottom_left_corner ne-resize sw-resize',-45)]:
        yield from add(names, transform(f'rotate({angle} 16 16)', size))
    yield from add('move fleur size_all all-scroll',path('M16 1L22 7H18V14H25V10L31 16L25 22V18H18V25H22L16 31L10 25H14V18H7V22L1 16L7 10V14H14V7H10Z'))
    yield from add('grab openhand', path('M8 16L5 8Q6 4 9 6L13 13L11 4Q14 0 16 4L18 12L19 5Q22 2 24 6L23 14L26 10Q30 8 30 12L27 23L22 30H11L2 19Q1 14 5 16L9 19Z'))
    yield from add('grabbing closedhand dnd-move dnd-none 4498f0e0c1937ffe01fd06f973665830 9081237383d90e509aa00f00170e968f fcf21c00b30f7e3f83fe0dfd12e71cff',path('M7 16V10Q9 6 12 9Q15 5 18 9Q22 7 24 11Q29 9 29 15V21L24 29H11L3 20Q1 14 7 16Z'))
    bar = 'M16 3V11M16 21V29M3 16H11M21 16H29'
    yield from add('crosshair cross tcross cell plus',path(bar,'none',EDGE,4)+path(bar,'none',LIGHT,1.8))
    yield from add('not-allowed forbidden no-drop dnd-no-drop circle crossed_circle 03b6e0fcb3499374a867c041f52298f0',
                   circle(16,16,13,'#ffb6d9')+circle(16,16,8.5,EDGE,'none')+path('M8 8L24 24','none','#ffb6d9',4))
    for names,d in [('zoom-in','M8 13H18M13 8V18'),('zoom-out','M8 13H18')]:
        yield from add(names,path('M18 21L26 30L30 26L21 18Z')+circle(13,13,10.5,SHADOW)+path(d,'none',LIGHT,2.4),(13,13))
    small = transform('scale(0.83)',arrow)
    for names,d in [
        ('copy dnd-copy 1081e37283d90000800003c07f3ef6bf 6407b0e94181790501fd1e167b474872 b66166c04f8c3109214a4fbd64a50fc8','M18 23H28M23 18V28'),
        ('alias link 3085a0e285430894940527032f8b26df 640fb0e74195791501fd1ed57b41487f a2a266d0498c3104214a47bd64ab0fc8','M19 27L27 19H20M27 19V26'),
        ('help whats_this question_arrow left_ptr_help 5c6cd98b3f3ebcb1f9c7f1c204630408 d9ce0ab605698f320427677b458ad60b','M20 20C20 16 26 16 26 20C26 22 23 22 23 24M23 27V27.2'),
        ('context-menu','M19 20H27M19 23H27M19 26H27')]:
        yield from add(names, small+circle(23,23,8,SHADOW)+path(d,'none',LIGHT,1.9),(3,3))
    def spin(n):
        return transform(f'rotate({n*30} 16 16)',circle(16,16,11,'none',EDGE,6)+circle(16,16,11,'none',SHADOW,3)+path('M5 16A11 11 0 0 1 24 8.5','none',LIGHT,3))
    yield from add('wait watch',[spin(n) for n in range(12)])
    yield from add('progress left_ptr_watch half-busy 00000000000000020006000e7e9ffc3f 08e8e1c95fe2fc01f976f1e063a24ccd 3ecb610c1bf2410f44200f48c40d3599',
                   [small+transform('translate(15 15) scale(0.54)',spin(n)) for n in range(12)], (3,3))


def svg(body,n):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{n}" height="{n}" viewBox="0 0 32 32">{body}</svg>').encode()


def render(body,n):
    # Supersample narrow edges before storing premultiplied ARGB32.
    image = QImage.fromData(svg(body,n*4),b'svg')
    if image.isNull():
        raise RuntimeError('The Qt SVG image plugin is unavailable.')
    return image.scaled(n,n,Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)


def xcursor(frames,hot,sizes):
    if sys.byteorder!='little':
        raise RuntimeError('This Xcursor writer requires little-endian PyQt.')
    count=len(frames)*len(sizes)
    header=bytearray(struct.pack('<4sIII',b'Xcur',16,0x10000,count))
    chunks=bytearray()
    for n in sizes:
        for body in frames:
            image=render(body,n)
            x,y=(int(p*n/32+.5) for p in hot)
            header.extend(struct.pack('<III',0xfffd0002,n,16+12*count+len(chunks)))
            chunks.extend(struct.pack('<9I',36,0xfffd0002,n,1,n,n,x,y,65 if len(frames)>1 else 0))
            chunks.extend(image.constBits().asstring(image.sizeInBytes()))
    return header+chunks


def build(folder,size):
    sizes=sorted(set(SIZES)|{size})
    (folder/'index.theme').write_text(INDEX)
    xdir=folder/'cursors'
    sdir=folder/'cursors_scalable'
    xdir.mkdir()
    sdir.mkdir()
    for names,frames,hot in artwork():
        name=names[0]
        (xdir/name).write_bytes(xcursor(frames,hot,sizes))
        (sdir/name).mkdir()
        metadata=[]
        for i,body in enumerate(frames):
            filename=f'{name}-{i:02}.svg'
            (sdir/name/filename).write_bytes(svg(body,32))
            meta=dict(filename=filename,nominal_size=32,hotspot_x=hot[0],hotspot_y=hot[1])
            if len(frames)>1:meta['delay']=65
            metadata.append(meta)
        (sdir/name/'metadata.json').write_text(json.dumps(metadata))
        for alias in names[1:]:
            for root in (xdir,sdir):(root/alias).symlink_to(name)


def fingerprint(folder, *, original_index=False):
    result=hashlib.sha256()
    for p in sorted(folder.rglob('*')):
        result.update(str(p.relative_to(folder)).encode()+b'\0')
        if p.is_symlink():
            result.update(b'link:'+os.readlink(p).encode())
        elif p.is_file():
            raw=p.read_bytes()
            # Only the exact display-name migration is interchangeable with
            # the original checksum. All cursor images and links remain covered.
            if original_index and p==folder/'index.theme' and raw==INDEX.encode():
                raw=LEGACY_INDEX.encode()
            result.update(b'file:'+hashlib.sha256(raw).digest())
        elif not p.is_dir():raise RuntimeError('Unexpected cursor file type.')
    return result.hexdigest()


def managed(before):
    return bool(before and DEST.is_dir() and not DEST.is_symlink() and
                (fingerprint(DEST)==before['digest'] or
                 fingerprint(DEST,original_index=True)==before['digest']))


def update_label(before):
    index=DEST/'index.theme'
    if index.is_symlink() or index.read_bytes()!=LEGACY_INDEX.encode():return
    with tempfile.TemporaryDirectory(prefix='.prism-label-',dir=DEST.parent) as tmp:
        staged=Path(tmp)/'index.theme'
        staged.write_text(INDEX)
        if index.is_symlink() or fingerprint(DEST)!=before['digest']:
            raise RuntimeError('Pointer files changed during update.')
        staged.replace(index)
    if not managed(before):raise RuntimeError('Unable to verify the pointer files.')


def local_settings():
    result={}
    mouse=False
    if CONFIG.is_file():
        for line in CONFIG.read_text().splitlines():
            if line.startswith('['):mouse=(line=='[Mouse]')
            key,_,value=line.partition('=')
            if mouse and key in ('cursorSize','cursorTheme'):result[key]=value
    return result


def state():
    # Read the layered KDE defaults, including Kubuntu's preferred pointer size.
    values={}
    for key,default in [('cursorTheme','breeze_cursors'),('cursorSize','24')]:
        values[key]=subprocess.check_output(['/usr/bin/kreadconfig6','--file','kcminputrc','--group','Mouse','--key',key,'--default',default],text=True,timeout=6).strip()
    return values['cursorTheme'],int(values['cursorSize'])


def select(theme,size):
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*',theme) or not 8<=size<=256:
        raise RuntimeError('Unexpected cursor configuration.')
    subprocess.run(['/usr/bin/plasma-apply-cursortheme','--size',str(size),theme],check=True,timeout=15)
    if state()!=(theme,size):raise RuntimeError('KDE did not retain the requested cursor and size.')


def restore(before):
    theme,size=state()
    if theme==before['theme']:return
    if theme!=NAME:raise RuntimeError('The cursor was changed independently. Leaving it as selected.')
    select(before['theme'],size)
    # Revert to inherited settings when the user had no local override.
    for key in ('cursorTheme','cursorSize'):
        if key not in before['local'] and key in local_settings() and (key=='cursorTheme' or size==before['size']):
            subprocess.run(['/usr/bin/kwriteconfig6','--file',str(CONFIG),'--group','Mouse','--key',key,'--delete'],check=True,timeout=6)
    if state()!=(before['theme'],size):raise RuntimeError('Check the restored KDE cursor settings.')


def run(mode):
    if os.geteuid()==0:raise RuntimeError('Run as the current desktop user.')
    if mode=='status':
        theme,size=state()
        print('KDE pointer','Prism' if theme==NAME else theme,'size',size,'Prism installed',DEST.is_dir())
        return
    if BEFORE.is_symlink() or BEFORE.parent.is_symlink() or DEST.is_symlink() or DEST.parent.is_symlink():
        raise RuntimeError('Unexpected link in the cursor installation paths.')
    before=json.loads(BEFORE.read_text()) if BEFORE.exists() else None
    if mode=='restore':
        # Keep the inactive files available to applications using a cached theme.
        if before:restore(before)
        return
    theme,size=state()
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_.-]*',theme) or not 8<=size<=256:
        raise RuntimeError('Check the current Kubuntu pointer theme and size.')
    if DEST.exists():
        if not managed(before):
            raise RuntimeError('Existing Prism folder is unmanaged or modified. Leaving it alone.')
        if theme not in (NAME,before['theme']):raise RuntimeError('The pointer has changed since its backup.')
        update_label(before)
        if theme==NAME:return
    else:
        if theme==NAME or before:raise RuntimeError('Cursor backup and installed files disagree.')
        DEST.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.prism-',dir=DEST.parent) as tmp:
            stage=Path(tmp)/NAME
            stage.mkdir()
            build(stage,size)
            before=dict(theme=theme,size=size,local=local_settings(),digest=fingerprint(stage))
            BEFORE.parent.mkdir(mode=0o700,exist_ok=True)
            with BEFORE.open('x') as stream:json.dump(before,stream,indent=2)
            if DEST.exists() or DEST.is_symlink():raise RuntimeError('Cursor folder changed during generation.')
            stage.rename(DEST)
    if state()!=(theme,size):raise RuntimeError('Cursor changed during generation. No selection made.')
    try:select(NAME,size)
    except BaseException:
        restore(before)
        raise


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',nargs='?',choices=('apply','restore','status'),default='status')
    os.umask(0o077)
    args=parser.parse_args()
    run(args.mode)
    if args.mode!='status':run('status')
