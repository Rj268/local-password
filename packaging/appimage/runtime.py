"""Keep the AppImage's bundled libraries away from programs the app starts.

PyInstaller and its GTK hooks point LD_LIBRARY_PATH, GI_TYPELIB_PATH,
GDK_PIXBUF_MODULE_FILE and similar variables into the bundle. A web browser or
xclip started from the app would load those libraries instead of its own and
could crash, so every subprocess gets the environment the AppImage started with.

Every desktop has /etc/fonts/fonts.conf, which the bundled fontconfig reads. A
system without one (a minimal container) gets a bundled configuration that
looks in the usual font folders, instead of fontconfig's warning.
"""
import os
import subprocess
import sys

if sys.platform.startswith('linux') and getattr(sys, 'frozen', False):
    _bundle = getattr(sys, '_MEIPASS', '')
    _appdir = os.environ.get('APPDIR', '')
    if not os.environ.get('FONTCONFIG_FILE') and not os.path.exists('/etc/fonts/fonts.conf'):
        os.environ['FONTCONFIG_FILE'] = os.path.join(_bundle, 'etc', 'fonts', 'fonts.conf')

    def _outside_environment(environment):
        clean = {}
        for key, value in environment.items():
            if key.endswith('_ORIG'):
                continue
            if f'{key}_ORIG' in environment:
                # PyInstaller saved what the variable held before it changed it.
                clean[key] = environment[f'{key}_ORIG']
                continue
            inside = [p for p in (_bundle, _appdir) if p]
            if any(p in value for p in inside):
                parts = [part for part in value.split(os.pathsep) if not any(part.startswith(p) for p in inside)]
                if parts and os.pathsep in value:
                    clean[key] = os.pathsep.join(parts)
                continue
            clean[key] = value
        return {key: value for key, value in clean.items() if value}

    _popen_init = subprocess.Popen.__init__

    def _init(self, *args, **kwargs):
        if kwargs.get('env') is None:
            kwargs['env'] = _outside_environment(dict(os.environ))
        _popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _init
