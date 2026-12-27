# -*- coding: utf-8 -*-
import time
import BattleReplay
import BigWorld
from gui.mods.elk_rda import core
_last_broadcast_time = 0.0
_last_broadcast_pct = 100.0
_INCOMING_MERGE_WINDOW = 3.0
_INCOMING_FAST_RELOAD_LIMIT = 7.0
_INCOMING_FAST_STOP_FIRE_TIMEOUT = 7.5
_incoming_timer = {'slow': None, 'fast': None}
_incoming_token = {'slow': 0, 'fast': 0}


def _incoming_cache(kind):
    return core.incomingFastDamageCache if kind == 'fast' else core.incomingDamageCache


def _update_incoming_active():
    core.incomingTimerActive = bool(core.incomingDamageCache or core.incomingFastDamageCache)


def _cancel_incoming_timer(kind):
    _incoming_token[kind] += 1
    cb = _incoming_timer[kind]
    _incoming_timer[kind] = None
    if cb is not None:
        try:
            BigWorld.cancelCallback(cb)
        except Exception:
            pass


def _schedule_incoming_timeout(kind, delay):
    _cancel_incoming_timer(kind)
    token = _incoming_token[kind]
    _incoming_timer[kind] = BigWorld.callback(
        delay, lambda k=kind, t=token: _on_incoming_timeout(k, t))


def _on_incoming_timeout(kind, token):
    if token != _incoming_token[kind]:
        return
    _incoming_timer[kind] = None
    cache = _incoming_cache(kind)
    if not cache:
        _update_incoming_active()
        return
    if kind == 'fast':
        last = cache.get('lastFastHit', 0.0)
        remain = _INCOMING_FAST_STOP_FIRE_TIMEOUT - (time.time() - last)
        if remain > 0.05:
            _incoming_timer[kind] = BigWorld.callback(
                remain, lambda k=kind, t=token: _on_incoming_timeout(k, t))
            return
        _flush_incoming_bucket('fast', reason='fast_stop_fire')
    else:
        _flush_incoming_bucket('slow', reason='timeout')


def _is_fast_reload_attacker(attackerID):
    try:
        est = core.getEffectiveReload(attackerID, is_self=False)
        return est is not None and 0 < float(est) <= _INCOMING_FAST_RELOAD_LIMIT
    except Exception:
        return False


def _init_incoming_cache(cache, attackerID, defenderID, shotUsed, isSpectator):
    cache['attackerID'] = attackerID
    cache['defenderID'] = defenderID
    cache['shotUsed'] = shotUsed
    cache['damage'] = 0
    cache['hits'] = 0
    cache['shots'] = 0
    cache['attackerSet'] = set()
    cache['isSpectator'] = isSpectator
    cache['fastAttackers'] = set()
    cache['lastFastHit'] = 0.0


def reset_health_flags():
    global _last_broadcast_time
    global _last_broadcast_pct
    _last_broadcast_time = 0.0
    _last_broadcast_pct = 100.0
    core.low_hp_50_used[0] = False
    core.low_hp_20_used[0] = False


def reset_incoming_state():
    """取消受击累计回调并清空缓存（换场调用）。"""
    for kind in ('slow', 'fast'):
        _cancel_incoming_timer(kind)
        _incoming_cache(kind).clear()
    _update_incoming_active()


def _flush_incoming_bucket(kind, reason='timeout'):
    _cancel_incoming_timer(kind)
    cache = _incoming_cache(kind)
    if not cache:
        _update_incoming_active()
        return
    try:
        attackerID = cache.get('attackerID')
        defenderID = cache.get('defenderID')
        totalDamage = cache.get('damage', 0)
        totalHits = cache.get('hits', 0)
        totalShots = cache.get('shots', 0)
        shotUsed = cache.get('shotUsed')
        attackerSet = cache.get('attackerSet', set())
        isSpectator = cache.get('isSpectator', False)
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
                core.log('INCOMING', u'%s: %d dmg from %d attackers -> broadcast'
                         % (reason, totalDamage, attackerCount))
            else:
                core.log('INCOMING', u'%s: %d dmg < threshold -> no broadcast'
                         % (reason, totalDamage))
    except Exception:
        core.log_exc('INCOMING-FLUSH')
    finally:
        cache.clear()
        _update_incoming_active()


def flush_incoming_damage(reason='timeout'):
    """结算全部受击累计（慢装填按原 3 秒窗口；快装填按停止开火/未击穿）。"""
    _flush_incoming_bucket('slow', reason=reason)
    if core.incomingFastDamageCache:
        _flush_incoming_bucket(
            'fast',
            reason='fast_stop_fire' if reason == 'timeout' else reason)


def trigger_incoming(attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed, isSpectator = False):
    cfg = core.ElkRDA_settings.get('announce_incoming_damage') or {}
    if not cfg.get('enabled', False):
        return
    is_fast = _is_fast_reload_attacker(attackerID)
    if is_fast and damage <= 0:
        fast_cache = core.incomingFastDamageCache
        if (fast_cache and fast_cache.get('damage', 0) > 0
                and attackerID in fast_cache.get('fastAttackers', set())):
            _flush_incoming_bucket('fast', reason='fast_non_pen')
        return
    if shotUsed is None:
        return
    kind = 'fast' if is_fast else 'slow'
    cache = _incoming_cache(kind)
    was_active = bool(cache)
    if not was_active:
        _init_incoming_cache(cache, attackerID, defenderID, shotUsed, isSpectator)
    elif cache.get('shotUsed') is None:
        cache['shotUsed'] = shotUsed
    if 'fastAttackers' not in cache:
        cache['fastAttackers'] = set()
    if 'lastFastHit' not in cache:
        cache['lastFastHit'] = 0.0
    cache['damage'] += damage
    cache['hits'] += hitsDamage
    cache['shots'] += hitsTotal
    cache['attackerSet'].add(attackerID)
    if is_fast:
        cache['fastAttackers'].add(attackerID)
        cache['lastFastHit'] = time.time()
        _update_incoming_active()
        _schedule_incoming_timeout('fast', _INCOMING_FAST_STOP_FIRE_TIMEOUT)
    elif not was_active:
        # 慢装填目标：保持原有从首次受击起固定 3 秒合并，且不受快装填目标影响。
        _update_incoming_active()
        _schedule_incoming_timeout('slow', _INCOMING_MERGE_WINDOW)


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