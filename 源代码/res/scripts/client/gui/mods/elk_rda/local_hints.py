# -*- coding: utf-8 -*-
"""
ElkRDA 本地提示模块。
负责：incoming / incoming_nodamage / outgoing / outgoing_nodamage 的本地显示。
"""
import BigWorld
from gui.mods.elk_rda import core

# 单发炮连续发射合并窗口（秒）：游戏连续发射判定 6 秒 + 0.5 秒回调缓冲。
# 只有装填 <=6 秒的单发炮才会被游戏视为连续发射；更慢的单发炮立即显示。
_SINGLE_SHOT_HINT_WINDOW = 6.5
_SINGLE_SHOT_HINT_RELOAD_LIMIT = 6.0
_single_hint_cache = {}


def reset_hint_state():
    """换场时取消单发炮本地提示合并回调并清空缓存。"""
    for entry in list(_single_hint_cache.values()):
        cb = entry.get('cb') if entry else None
        if cb is not None:
            try:
                BigWorld.cancelCallback(cb)
            except Exception:
                pass
    _single_hint_cache.clear()


def _is_single_shot_merge_eligible(attackerID, gunInstallationIndex, isSelfAttacker=False):
    """是否走单发炮 6 秒合并：非 SPG、非多发射击武器，装填 <=6 秒，且连发压缩开关开启。"""
    try:
        cfg = core.ElkRDA_settings.get('burst_compression') or {}
        if not cfg.get('enabled', True):
            return False
    except Exception:
        return False
    if attackerID is None:
        return False
    try:
        if gunInstallationIndex is not None and int(gunInstallationIndex) != 0:
            return False
    except Exception:
        return False
    try:
        BWP = BigWorld.player()
        arena = getattr(BWP, 'arena', None) if BWP is not None else None
        if arena is None:
            return False
        attacker = arena.vehicles.get(attackerID)
        if attacker is None or attacker.get('vehicleType') is None:
            return False
        tags = attacker['vehicleType'].type.tags
        if 'SPG' in tags:
            return False
        if core.isAutocannonTank(attacker):
            return False
        if core.isMultiHitWeapon(attacker):
            return False
        if core.isAutoReloadGun(attacker):
            return False
        if core.getDualGunType(attacker) is not None:
            return False
        gun = attacker['vehicleType'].gun
        burst = getattr(gun, 'burst', None)
        if burst and len(burst) > 0 and int(burst[0]) > 1:
            return False
        clip = getattr(gun, 'clip', None)
        if clip and len(clip) > 0 and int(clip[0]) > 1:
            return False
        est = None
        if not isSelfAttacker:
            try:
                fn = getattr(core, 'getEnemyReloadMeasured', None)
                if fn is not None:
                    est = fn(attackerID)
            except Exception:
                est = None
        if est is None:
            est = core.getEffectiveReload(attackerID, is_self=bool(isSelfAttacker))
        if est is None or float(est) > _SINGLE_SHOT_HINT_RELOAD_LIMIT:
            return False
        return True
    except Exception:
        return False


def _flush_single_hint(key):
    entry = _single_hint_cache.pop(key, None)
    if entry is None:
        return
    try:
        _show_damage_hint_now(
            entry.get('attackerID'), entry.get('defenderID'),
            entry.get('damage', 0), entry.get('hitsDamage', 0),
            entry.get('hitsTotal', 0), entry.get('shotUsed'),
            entry.get('isSelfAttacker', False), entry.get('isSelfDefender', False),
            entry.get('isSpecDefender', False),
            gunInstallationIndex=entry.get('gunInstallationIndex')
        )
        core.log('HINT-MERGE', u'6s merged: attacker=%s defender=%s dmg=%s hits=%s/%s'
                 % (entry.get('attackerID'), entry.get('defenderID'),
                    entry.get('damage', 0), entry.get('hitsDamage', 0),
                    entry.get('hitsTotal', 0)))
    except Exception:
        core.log_exc('HINT-MERGE')


def _show_damage_hint_now(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                          isSelfAttacker, isSelfDefender, isSpecDefender,
                          gunInstallationIndex=None):
    """受到伤害/造成伤害的本地提示（立即显示）"""
    if isSelfAttacker:
        if damage > 0:
            if core.ElkRDA_settings['outgoing']['enabled']:
                core.showMessage(core.formatMessage(
                    core.ElkRDA_settings['outgoing']['format'], attackerID, defenderID,
                    damage, hitsDamage, hitsTotal, shotUsed,
                    localHint=True, dirVehicleID=defenderID,
                    gunInstallationIndex=gunInstallationIndex
                ))
        elif core.ElkRDA_settings['outgoing_nodamage']['enabled']:
            core.showMessage(core.formatMessage(
                core.ElkRDA_settings['outgoing_nodamage']['format'], attackerID, defenderID,
                damage, hitsDamage, hitsTotal, shotUsed,
                localHint=True, dirVehicleID=defenderID,
                gunInstallationIndex=gunInstallationIndex
            ))
    if isSelfDefender or isSpecDefender:
        if not core.ElkRDA_settings['only_spotted'] or core.isVehicleSpotted(attackerID):
            if damage > 0:
                if core.ElkRDA_settings['incoming']['enabled']:
                    core.showMessage(core.formatMessage(
                        core.ElkRDA_settings['incoming']['format'], attackerID, defenderID,
                        damage, hitsDamage, hitsTotal, shotUsed,
                        localHint=True, gunInstallationIndex=gunInstallationIndex
                    ))
            elif core.ElkRDA_settings['incoming_nodamage']['enabled']:
                core.showMessage(core.formatMessage(
                    core.ElkRDA_settings['incoming_nodamage']['format'], attackerID, defenderID,
                    damage, hitsDamage, hitsTotal, shotUsed,
                    localHint=True, gunInstallationIndex=gunInstallationIndex
                ))


def show_damage_hint(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                     isSelfAttacker, isSelfDefender, isSpecDefender,
                     gunInstallationIndex=None):
    """受到伤害/造成伤害的本地提示。

    单发炮装填 <=6 秒时，同一攻击者对同一目标的命中在 6 秒滑动窗口内合并显示，
    避免快射速单发炮连续刷本地提示；装填 >6 秒的单发炮立即显示；
    多发射击武器继续走 dispatcher 的连发压缩。
    """
    if _is_single_shot_merge_eligible(attackerID, gunInstallationIndex, isSelfAttacker):
        key = (attackerID, defenderID)
        entry = _single_hint_cache.get(key)
        if entry is not None:
            cb = entry.get('cb')
            if cb is not None:
                try:
                    BigWorld.cancelCallback(cb)
                except Exception:
                    pass
            entry['damage'] = entry.get('damage', 0) + damage
            entry['hitsDamage'] = entry.get('hitsDamage', 0) + hitsDamage
            entry['hitsTotal'] = entry.get('hitsTotal', 0) + hitsTotal
            if shotUsed is not None:
                entry['shotUsed'] = shotUsed
            if gunInstallationIndex is not None:
                entry['gunInstallationIndex'] = gunInstallationIndex
            entry['isSelfAttacker'] = isSelfAttacker
            entry['isSelfDefender'] = isSelfDefender
            entry['isSpecDefender'] = isSpecDefender
        else:
            entry = {
                'cb': None,
                'attackerID': attackerID,
                'defenderID': defenderID,
                'damage': damage,
                'hitsDamage': hitsDamage,
                'hitsTotal': hitsTotal,
                'shotUsed': shotUsed,
                'gunInstallationIndex': gunInstallationIndex,
                'isSelfAttacker': isSelfAttacker,
                'isSelfDefender': isSelfDefender,
                'isSpecDefender': isSpecDefender,
            }
            _single_hint_cache[key] = entry
        entry['cb'] = BigWorld.callback(
            _SINGLE_SHOT_HINT_WINDOW,
            lambda k=key: _flush_single_hint(k)
        )
        return

    _show_damage_hint_now(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                          isSelfAttacker, isSelfDefender, isSpecDefender,
                          gunInstallationIndex=gunInstallationIndex)