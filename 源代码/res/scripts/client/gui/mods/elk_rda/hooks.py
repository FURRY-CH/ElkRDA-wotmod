# -*- coding: utf-8 -*-
import BigWorld
import time
import Vehicle
from constants import (
    ATTACK_REASONS, ATTACK_REASON, VEHICLE_HIT_EFFECT,
    SPECIAL_VEHICLE_HEALTH,
)
from VehicleEffects import DamageFromShotDecoder
from vehicle_systems.tankStructure import TankPartIndexes
from gui.mods.elk_rda import core
from gui.mods.elk_rda import broadcast_simple
from gui.mods.elk_rda import broadcast_black_gun
from gui.mods.elk_rda import dispatcher

try:
    from DamageComponents import DamageZoneType
    _FIRE_DAMAGE_ZONE = int(DamageZoneType.FIRE_DAMAGE_ZONE)
except Exception:
    _FIRE_DAMAGE_ZONE = None

_old_on_health = None
_old_show_damage_shot = None
_old_show_damage_explosion = None


def _extract_attack_reason_ext_id(args):
    if args:
        return args[0]
    return None


# ---- 命中信息暂存：把炮位索引带到 onHealthChanged ----
# showDamageFromShot / showDamageFromExplosion 自带 gunInstallationIndex（炮位索引），
# 但 onHealthChanged 没有这个参数，只能靠这层暂存传递。
# 同一辆车的主炮和特殊武器（辅助武器/同轴火箭发射器）可能几乎同时命中，
# 只有一个 lastHitEffectsIndex 会被后一次命中覆盖 → 两次攻击的弹种/装填错位，
# 所以这里按到达顺序保存多条未匹配命中，onHealthChanged 时按「攻击者」+「伤害值」取回。
_HIT_RECORD_TTL = 2.0


def _remember_hit(self, attackerID, effectsIndex, gunInstallationIndex, damage):
    """记下一条 showDamageFromShot / showDamageFromExplosion 的命中信息。"""
    try:
        # 没有造成伤害的命中（跳弹/未击穿）不会有随后的 onHealthChanged，不记录，
        # 免得残留记录被下一次伤害错配
        if damage is not None and float(damage) <= 0:
            return
        now = time.time()
        records = getattr(self, 'pendingHitRecords', None)
        if records is None:
            records = []
            self.pendingHitRecords = records
        records[:] = [r for r in records if now - r[0] <= _HIT_RECORD_TTL]
        records.append((now, attackerID, effectsIndex, gunInstallationIndex, damage))
        # 诊断（临时）：只记自己车受击，用于核对炮位/弹种配对
        try:
            if self.id == BigWorld.player().playerVehicleID:
                core.log('DIAG-HIT', u'remember att=%s fx=%s gun=%s dmg=%s n=%d'
                         % (attackerID, effectsIndex, gunInstallationIndex, damage, len(records)))
        except Exception:
            pass
    except Exception:
        pass


def _take_hit(self, attackerID, damage):
    """取回与本次 onHealthChanged 对应的命中记录；没有则返回 None。"""
    try:
        now = time.time()
        records = getattr(self, 'pendingHitRecords', None)
        if not records:
            return None
        records[:] = [r for r in records if now - r[0] <= _HIT_RECORD_TTL]
        picked = None
        # 优先取「攻击者相同 + 伤害值相同」的那条（同车两种武器同帧命中时靠伤害区分）
        for i, rec in enumerate(records):
            if rec[1] != attackerID:
                continue
            try:
                if damage is not None and rec[4] is not None and abs(float(rec[4]) - float(damage)) < 0.01:
                    picked = i
                    break
            except Exception:
                pass
        if picked is None:
            # 退而求其次：同一攻击者里取伤害最接近的一条（残余血量截断/过杀时伤害
            # 可能小于 showDamageFromShot 记录的原始值，不能简单取最早一条）
            target = None
            try:
                target = float(damage) if damage is not None else None
            except Exception:
                target = None
            best_score = None
            for i, rec in enumerate(records):
                if rec[1] != attackerID:
                    continue
                diff = 0.0
                try:
                    if target is not None and rec[4] is not None:
                        diff = abs(float(rec[4]) - target)
                    elif rec[4] is not None:
                        diff = abs(float(rec[4]))
                except Exception:
                    diff = 0.0
                score = (diff, i)
                if best_score is None or score < best_score:
                    best_score = score
                    picked = i
        if picked is None:
            return None
        return records.pop(picked)
    except Exception:
        return None


def _extract_installation_index(args, pos):
    """从 *args 里按位置取 gunInstallationIndex，取不到返回 None。"""
    try:
        if len(args) > pos and args[pos] is not None:
            return int(args[pos])
    except Exception:
        pass
    return None


def _reason_str(attackReasonID):
    try:
        return ATTACK_REASONS[attackReasonID]
    except Exception:
        return None


def _is_fire_damage(attackReasonID, attackReasonExtID):
    reason = _reason_str(attackReasonID)
    if reason == ATTACK_REASON.FIRE:
        return True
    if reason == ATTACK_REASON.DAMAGE_ZONE and attackReasonExtID is not None and _FIRE_DAMAGE_ZONE is not None:
        try:
            return int(attackReasonExtID) == _FIRE_DAMAGE_ZONE
        except Exception:
            return False
    return False


def _classify_special_death(newHealth, attackReasonID, attackReasonExtID):
    """
    特殊死亡编码必须同时校验 attackReasonID：
      - -3  + FIRE/DAMAGE_ZONE -> fuel_exploded（纯烧死，播报）
      - -3  + SHOT             -> kill_skip（被炮弹击毁，游戏已有通报，不播报）
      - -2  + WORLD_COLLISION  -> fall_ramming
      - -13 + SHOT/FIRE        -> ammo_bay_exploded
      - -5  + FIRE/SHOT        -> ammo_bay_destroyed
      - -29 + SHOT/FIRE        -> turret_detached
      - 其他负数               -> None（溢出，走普通流程）
    """
    if newHealth >= 0:
        return None

    reason = _reason_str(attackReasonID)
    is_fire = _is_fire_damage(attackReasonID, attackReasonExtID)
    is_shot = (reason == ATTACK_REASON.SHOT)
    is_world_collision = (reason == ATTACK_REASON.WORLD_COLLISION)

    try:
        if newHealth == SPECIAL_VEHICLE_HEALTH.FUEL_EXPLODED:  # -3
            if is_fire:
                return 'fuel_exploded'
            if is_shot:
                return 'kill_skip'
            core.log('SPECIAL-DEATH', u'-3 with reason=%s -> unknown' % reason)
            return None

        if newHealth == SPECIAL_VEHICLE_HEALTH.DESTR_BY_FALL_RAMMING:  # -2
            if is_world_collision:
                return 'fall_ramming'
            core.log('SPECIAL-DEATH', u'-2 with reason=%s -> overflow' % reason)
            return None

        if newHealth == SPECIAL_VEHICLE_HEALTH.AMMO_BAY_EXPLODED:  # -13
            if is_shot or is_fire:
                return 'ammo_bay_exploded'
            return None

        if newHealth == SPECIAL_VEHICLE_HEALTH.AMMO_BAY_DESTROYED:  # -5
            if is_fire or is_shot:
                return 'ammo_bay_destroyed'
            return None

        if newHealth == SPECIAL_VEHICLE_HEALTH.TURRET_DETACHED:  # -29
            if is_shot or is_fire:
                return 'turret_detached'
            return None
    except Exception:
        core.log_exc('SPECIAL-DEATH-CLASSIFY')

    core.log('SPECIAL-DEATH', u'newHealth=%s reason=%s -> overflow/unknown'
             % (newHealth, reason))
    return None


def _new_on_health_changed(self, newHealth, oldHealth, attackerID, attackReasonID, *args, **kwargs):
    global _old_on_health
    attackReasonExtID = _extract_attack_reason_ext_id(args)
    quickReturn = newHealth > 0 and self.health <= 0 or not self.isStarted
    _old_on_health(self, newHealth, oldHealth, attackerID, attackReasonID, *args, **kwargs)

    BWP = BigWorld.player()
    try:
        cur_uid = BWP.arena.arenaUniqueID if BWP.arena is not None else None
    except Exception:
        cur_uid = None

    if cur_uid != core._last_arena_uid[0]:
        core._last_arena_uid[0] = cur_uid
        # 诊断（临时）：换场前还有多少跨场残留状态
        try:
            core.log('DIAG-ARENA', u'reset: incomingTimer=%s incomingCache=%d incomingFastCache=%d spgCache=%d outCache=%d burstCache=%d lastShot=%d spgDir=%d'
                     % (core.incomingTimerActive, len(core.incomingDamageCache),
                        len(core.incomingFastDamageCache), len(core.spgDamageCache),
                        len(core.outgoingDamageCache), len(core.burstCache), len(core._last_shot_used),
                        len(getattr(core.spg_direction, '_dir_by_attacker', {}))))
        except Exception:
            pass
        core.playerMaxHealth = 0
        core._vehicle_max_health.clear()
        core.low_hp_tracked_id[0] = None
        core.reset_broadcast_queue()
        broadcast_simple.reset_health_flags()
        broadcast_black_gun.reset_all()
        dispatcher.reset_arena_state()
        core.log('LOWHP', u'arena changed uid=%s -> reset all' % cur_uid)

    if 0 <= newHealth < oldHealth:
        damage = oldHealth - newHealth
        track_id = None
        track_max = 0
        is_spectator = False
        if self.id == BWP.playerVehicleID:
            if core.playerMaxHealth == 0:
                core.playerMaxHealth = newHealth + damage
            track_id = self.id
            track_max = core.playerMaxHealth
        elif core.ElkRDA_settings.get('spectator', False) and not BWP.isVehicleAlive:
            ctrl = getattr(BWP.inputHandler, 'ctrl', None)
            spectatedID = getattr(ctrl, 'curVehicleID', None) if ctrl is not None else None
            if spectatedID is not None and spectatedID == self.id and BWP.arena is not None:
                spec = BWP.arena.vehicles.get(spectatedID)
                if spec is not None and spec.get('team') == BWP.team:
                    track_id = spectatedID
                    is_spectator = True
                    track_max = core._vehicle_max_health.get(spectatedID, 0)
                    if track_max <= 0:
                        try:
                            track_max = self.typeDescriptor.maxHealth
                        except Exception:
                            track_max = newHealth + damage
                        if track_max > 0:
                            core._vehicle_max_health[spectatedID] = track_max
        if track_id is not None and newHealth > 0 and track_max > 0:
            broadcast_simple.check_health_milestones(track_id, newHealth, track_max, is_spectator)

    if quickReturn:
        return

    # ---- 1) 特殊死亡（需 reasonID 校验）----
    if newHealth < 0:
        death_kind = _classify_special_death(newHealth, attackReasonID, attackReasonExtID)
        if death_kind is not None:
            actual_damage = getattr(self, 'lastShotDamage', 0) or 0
            core.log('SPECIAL-DEATH', u'veh=%s kind=%s newHealth=%s attacker=%s reasonID=%s actual_damage=%s'
                     % (self.id, death_kind, newHealth, attackerID, attackReasonID, actual_damage))
            dispatcher.handle_special_death(attackerID, self.id, death_kind, oldHealth, attackReasonID,
                                            actual_damage=actual_damage)
            return
        # 溢出：不 return，继续走后续普通流程

    # ---- 2) 起火伤害累积 ----
    if _is_fire_damage(attackReasonID, attackReasonExtID):
        damage = oldHealth - newHealth
        if damage > 0:
            dispatcher.handle_fire_damage(attackerID, self.id, damage)
        return

    reason = _reason_str(attackReasonID)

    # ---- 3) 撞击 ----
    if reason == ATTACK_REASON.RAM:
        damage = oldHealth - newHealth
        if damage > 0:
            dispatcher.handle_ramming_damage(attackerID, self.id, damage)
        return

    # ---- 4) 世界碰撞 / 坠落 ----
    if reason == ATTACK_REASON.WORLD_COLLISION:
        damage = oldHealth - newHealth
        if damage > 0:
            dispatcher.handle_world_collision_damage(attackerID, self.id, damage)
        return

    # ---- 5) 普通 'shot' 分支 ----
    if reason != ATTACK_REASON.SHOT:
        return

    if hasattr(self, '__callback_nodmg'):
        try:
            BigWorld.cancelCallback(self.__callback_nodmg)
        except ValueError:
            pass
        del self.__callback_nodmg

    # 先从「未匹配命中」里取本次伤害对应的那一条（含伤害值 / 效果索引 / 炮位索引）。
    # 取不到再退回旧的单槽 lastHitEffectsIndex（保持旧行为，避免漏报）。
    damage_taken = oldHealth - newHealth
    hit = _take_hit(self, attackerID, damage_taken)
    # 诊断（临时）：本次受击的配对来源与炮位
    try:
        core.log('DIAG-HIT', u'health veh=%s att=%s dmg=%s hit=%s pending=%d lastFx=%s lastGun=%s'
                 % (self.id, attackerID, damage_taken,
                    ('None' if hit is None else (hit[2], hit[3], hit[4])),
                    len(getattr(self, 'pendingHitRecords', None) or ()),
                    getattr(self, 'lastHitEffectsIndex', None),
                    getattr(self, 'lastHitGunInstallationIndex', None)))
    except Exception:
        pass
    if hit is not None:
        _, _recAttacker, recEffectsIndex, recInstallationIndex, _recDamage = hit
        is_kill = (newHealth <= 0)
        dispatcher.announce_damage_proxy(
            attackerID, self.id, damage_taken, recEffectsIndex, is_kill,
            gunInstallationIndex=recInstallationIndex
        )
    elif hasattr(self, 'lastHitEffectsIndex'):
        is_kill = (newHealth <= 0)
        dispatcher.announce_damage_proxy(
            attackerID, self.id, damage_taken, self.lastHitEffectsIndex, is_kill,
            gunInstallationIndex=getattr(self, 'lastHitGunInstallationIndex', None)
        )


def _new_show_damage_from_shot(self, attackerID, points, effectsIndex, *a, **kw):
    global _old_show_damage_shot
    # 参数顺序（Vehicle.showDamageFromShot）：
    #   prefabEffIndex, damage, damageFactor, lastMaterialIsShield, shellVelocity, gunInstallationIndex
    shotDamage = None
    gunInstallationIndex = None
    try:
        if len(a) >= 2:
            self.lastShotDamage = a[1]
            shotDamage = a[1]
        elif len(a) >= 1:
            self.lastShotDamage = a[0]
            shotDamage = a[0]
    except Exception:
        pass
    gunInstallationIndex = _extract_installation_index(a, 5)

    _old_show_damage_shot(self, attackerID, points, effectsIndex, *a, **kw)
    if not self.isStarted:
        return

    self.lastHitEffectsIndex = effectsIndex
    self.lastHitGunInstallationIndex = gunInstallationIndex
    # 暂存本次命中的弹道/炮位信息，供随后的 onHealthChanged 取回
    _remember_hit(self, attackerID, effectsIndex, gunInstallationIndex, shotDamage)

    BWP = BigWorld.player()
    attacker = BWP.arena.vehicles.get(attackerID) if attackerID else None
    if attacker is not None:
        shotUsed = dispatcher._lookup_shot_used(attacker, effectsIndex, gunInstallationIndex)
        if shotUsed is not None:
            core._last_shot_used[self.id] = shotUsed
            try:
                shellUsed = shotUsed.shell
                if shellUsed.id not in core.shellImproved:
                    core.shellImproved[shellUsed.id] = core.isShellImproved(*shellUsed.id)
            except Exception:
                pass

    if hasattr(self, '__callback_nodmg'):
        try:
            del self.__callback_nodmg
        except Exception:
            pass

    maxComponentIdx = TankPartIndexes.ALL[-1]
    wheelsConfig = self.appearance.typeDescriptor.chassis.generalWheelsAnimatorConfig
    if wheelsConfig:
        maxComponentIdx += wheelsConfig.getNonTrackWheelsCount()
    decodedPoints = DamageFromShotDecoder.parseHitPoints(points, self.appearance.collisions)
    if not decodedPoints:
        return
    maxPriorityHitPoint = decodedPoints[-1]
    maxHitEffectCode = maxPriorityHitPoint.hitEffectCode
    hasDamageHit = DamageFromShotDecoder.hasDamaged(maxHitEffectCode)

    if not hasDamageHit:
        dispatcher.announce_damage_proxy(
            attackerID, self.id, 0, effectsIndex, False, gunInstallationIndex=gunInstallationIndex
        )
    elif maxHitEffectCode == VEHICLE_HIT_EFFECT.CRITICAL_HIT:
        self.__callback_nodmg = BigWorld.callback(
            0.2, lambda: dispatcher.announce_damage_proxy(
                attackerID, self.id, 0, effectsIndex, False, gunInstallationIndex=gunInstallationIndex
            )
        )


def _new_show_damage_from_explosion(self, attackerID, center, effectsIndex, damage, damageFactor, *args, **kwargs):
    global _old_show_damage_explosion
    # Vehicle.showDamageFromExplosion 最后还有一个 gunInstallationIndex
    gunInstallationIndex = _extract_installation_index(args, 0)
    try:
        self.lastShotDamage = damage
    except Exception:
        pass
    _old_show_damage_explosion(self, attackerID, center, effectsIndex, damage, damageFactor, *args, **kwargs)
    if not self.isStarted:
        return

    self.lastHitEffectsIndex = effectsIndex
    self.lastHitGunInstallationIndex = gunInstallationIndex
    _remember_hit(self, attackerID, effectsIndex, gunInstallationIndex, damage)
    if hasattr(self, '__callback_nodmg'):
        try:
            del self.__callback_nodmg
        except Exception:
            pass

    self.__callback_nodmg = BigWorld.callback(
        0.2, lambda: dispatcher.announce_damage_proxy(
            attackerID, self.id, 0, effectsIndex, False, gunInstallationIndex=gunInstallationIndex
        )
    )


def install():
    global _old_show_damage_shot
    global _old_on_health
    global _old_show_damage_explosion
    _old_on_health = Vehicle.Vehicle.onHealthChanged
    _old_show_damage_shot = Vehicle.Vehicle.showDamageFromShot
    _old_show_damage_explosion = Vehicle.Vehicle.showDamageFromExplosion
    Vehicle.Vehicle.onHealthChanged = _new_on_health_changed
    Vehicle.Vehicle.showDamageFromShot = _new_show_damage_from_shot
    Vehicle.Vehicle.showDamageFromExplosion = _new_show_damage_from_explosion
    core.log('HOOKS', u'Vehicle hooks installed (ammo/fire/ram/fall detection v8, kill_skip)')
