# -*- coding: utf-8 -*-
import time
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core
_last_broadcast_time = 0.0
_last_broadcast_pct = 100.0
_incoming_timer = [None]


def reset_health_flags():
    global _last_broadcast_time
    global _last_broadcast_pct
    _last_broadcast_time = 0.0
    _last_broadcast_pct = 100.0
    core.low_hp_50_used[0] = False
    core.low_hp_20_used[0] = False


def reset_incoming_state():
    """取消受击累计回调并清空缓存（换场调用）。"""
    cb = _incoming_timer[0]
    _incoming_timer[0] = None
    if cb is not None:
        try:
            BigWorld.cancelCallback(cb)
        except Exception:
            pass
    core.incomingTimerActive = False
    core.incomingDamageCache.clear()


def flush_incoming_damage():
    _incoming_timer[0] = None
    core.incomingTimerActive = False
    if not core.incomingDamageCache:
        return
    try:
        attackerID = core.incomingDamageCache.get('attackerID')
        defenderID = core.incomingDamageCache.get('defenderID')
        totalDamage = core.incomingDamageCache.get('damage', 0)
        totalHits = core.incomingDamageCache.get('hits', 0)
        totalShots = core.incomingDamageCache.get('shots', 0)
        shotUsed = core.incomingDamageCache.get('shotUsed')
        attackerSet = core.incomingDamageCache.get('attackerSet', set())
        isSpectator = core.incomingDamageCache.get('isSpectator', False)
        attackerCount = len(attackerSet)
        cfg = core.ElkRDA_settings.get('announce_incoming_damage') or {}
        fmt = cfg.get('format') or u''
        BWP = BigWorld.player()
        if (BWP is None or getattr(BWP, 'arena', None) is None):
            return
        if cfg.get('enabled', False) and fmt and not BattleReplay.g_replayCtrl.isPlaying and shotUsed is not None:
            if totalDamage >= cfg.get('min_damage', 700):
                prefix = core._getSpectatorPrefix() if isSpectator else u''
                msg = core.formatMessage(fmt, attackerID, defenderID, totalDamage, totalHits, totalShots, shotUsed, extraSubst={'attacker_count': attackerCount})
                core._do_broadcast(prefix + msg, category='incoming')
                core.log('INCOMING', u'3s accumulated: %d dmg from %d attackers -> broadcast' % (totalDamage, attackerCount))
    except Exception:
        core.log_exc('INCOMING-FLUSH')
    finally:
        core.incomingDamageCache.clear()


def trigger_incoming(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, isSpectator = False):
    cfg = core.ElkRDA_settings.get('announce_incoming_damage') or {}
    if not cfg.get('enabled', False) or shotUsed is None:
        return
    if not core.incomingTimerActive:
        core.incomingTimerActive = True
        _incoming_timer[0] = BigWorld.callback(3, flush_incoming_damage)
        core.incomingDamageCache['attackerID'] = attackerID
        core.incomingDamageCache['defenderID'] = defenderID
        core.incomingDamageCache['shotUsed'] = shotUsed
        core.incomingDamageCache['damage'] = 0
        core.incomingDamageCache['hits'] = 0
        core.incomingDamageCache['shots'] = 0
        core.incomingDamageCache['attackerSet'] = set()
        core.incomingDamageCache['isSpectator'] = isSpectator
    core.incomingDamageCache['damage'] += damage
    core.incomingDamageCache['hits'] += hitsDamage
    core.incomingDamageCache['shots'] += hitsTotal
    core.incomingDamageCache['attackerSet'].add(attackerID)


def announce_spg_hit(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, isSpectator):
    cfg = core.ElkRDA_settings.get('announce_spg') or {}
    if not cfg.get('enabled', False):
        return
    BWP = BigWorld.player()
    attacker = BWP.arena.vehicles.get(attackerID)
    if attacker is not None:
        if not cfg.get('only_spotted', False) or core.isVehicleSpotted(attackerID):
            if 'SPG' in attacker['vehicleType'].type.tags and core._isEnemyAttacker(attackerID):
                fmt = cfg.get('format') or u''
                if fmt:
                    msg = core.formatMessage(fmt, attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed)
                    prefix = core._getSpectatorPrefix() if isSpectator else u''
                    core._do_broadcast(prefix + msg, category='announce_spg')
                    core.log('SPG-HIT', u'enemy SPG hit %s for %d' % ('(spec)' if isSpectator else 'me', damage))


def check_health_milestones(vehicleID, newHealth, maxHealth, is_spectator=False):
    global _last_broadcast_time
    global _last_broadcast_pct
    # 切换追踪车辆（自己 ↔ 队友，或队友之间切换）时重置低血量状态
    if core.low_hp_tracked_id[0] != vehicleID:
        core.low_hp_tracked_id[0] = vehicleID
        reset_health_flags()
    if maxHealth <= 0 or newHealth <= 0 or BattleReplay.g_replayCtrl.isPlaying:
        return
    cfg = core.ElkRDA_settings.get('announce_low_health') or {}
    if not cfg.get('enabled', False):
        return
    prefix = core._getSpectatorPrefix() if is_spectator else u''
    high_threshold = cfg.get('threshold', 50)
    low_threshold = cfg.get('critical_threshold', 20)
    high_fmt = cfg.get('format') or u''
    low_fmt = cfg.get('critical_format') or high_fmt
    pct = newHealth * 100.0 / maxHealth
    pct_str = '{0:.1f}'.format(pct)
    if pct > high_threshold:
        if core.low_hp_50_used[0]:
            reset_health_flags()
            core.log('LOWHP', u'healed above %d%% -> reset flags' % high_threshold)
        return
    if pct <= low_threshold:
        if core.low_hp_20_used[0]:
            return
        core.low_hp_20_used[0] = True
        core.low_hp_50_used[0] = True
        if not low_fmt:
            return
        extraSubst = {'health_percent': pct_str}
        msg = core.formatMessage(low_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
        core._do_broadcast(prefix + msg, category='low_health')
        core.log('LOWHP', u'CRITICAL %s%% -> broadcast' % pct_str)
        return
    if not core.low_hp_50_used[0]:
        core.low_hp_50_used[0] = True
        _last_broadcast_time = time.time()
        _last_broadcast_pct = pct
        if high_fmt:
            extraSubst = {'health_percent': pct_str}
            msg = core.formatMessage(high_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
            core._do_broadcast(prefix + msg, category='low_health')
            core.log('LOWHP', u'%s%% -> broadcast (first < %d%%)' % (pct_str, high_threshold))
        return
    if _last_broadcast_pct - pct >= 10.0:
        now = time.time()
        if now - _last_broadcast_time >= 10.0:
            _last_broadcast_time = now
            _last_broadcast_pct = pct
            if high_fmt:
                extraSubst = {'health_percent': pct_str}
                msg = core.formatMessage(high_fmt, None, vehicleID, 0, 0, 0, None, extraSubst=extraSubst)
                core._do_broadcast(prefix + msg, category='low_health')
                core.log('LOWHP', u'%s%% -> broadcast (relative -10%%)' % pct_str)
