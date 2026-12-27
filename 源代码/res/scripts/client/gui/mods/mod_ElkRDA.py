# -*- coding: utf-8 -*-
from gui.mods.elk_rda import core
from gui.mods.elk_rda import settings_api
from gui.mods.elk_rda import hooks
from gui.mods.elk_rda import broadcast_black_gun
from gui.mods.elk_rda import spg_direction

core.loadConfig()
core.log('MEASURE', u'实测装填（数秒）%s'
         % (u'已启用' if core.isMeasuredReloadEnabled() else u'未启用（未开启或未勾选责任确认）'))
try:
    settings_api.install()
except Exception:
    core.log_exc('MODUI-INSTALL')

try:
    hooks.install()
except Exception:
    core.log_exc('HOOKS')

try:
    broadcast_black_gun.install()
except Exception:
    core.log_exc('BLACKGUN-GARAGE-INSTALL')

try:
    spg_direction.install()
except Exception:
    core.log_exc('SPGDIR-INSTALL')

if (core.ElkRDA_settings or {}).get('debug_pve_probe', False):
    try:
        from gui.mods.elk_rda import pve_probe
        pve_probe.install()
    except Exception:
        core.log_exc('PVE-DIAG-INSTALL')

try:
    core.install_reload_hook()
except Exception:
    core.log_exc('RELOAD-HOOK-INSTALL')

try:
    core.install_dual_gun_hook()
except Exception:
    core.log_exc('DUAL-HOOK-INSTALL')