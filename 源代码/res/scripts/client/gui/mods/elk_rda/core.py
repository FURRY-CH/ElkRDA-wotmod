# -*- coding: utf-8 -*-
import json
import os
import re
import time
import ResMgr
import traceback
from string import Template
import BigWorld
import Avatar
from constants import ITEM_DEFS_PATH
from items import vehicles
from messenger import MessengerEntry
from messenger.m_constants import PROTO_TYPE
from messenger.proto import proto_getter
from gui.mods.elk_rda import language

LOG_PATH = 'mods/configs/ElkRDA/ElkRDA.log'
LOG_ROTATE_SECONDS = 3600
_log_enabled = [True]
_log_rotate_enabled = [True]
_log_first_write = [True]
_log_start_time = [time.time()]
_live_reload_cache = {}
_live_reload_arena_uid = [None]
# 装填值来源一次性诊断标记（每场记录一次 live/est，便于核对广播与游戏显示差异）
_reload_dbg_seen = [None]
_old_update_gun_reload = [None]
_live_reload_hook_installed = [False]
_dual_gun_cache = {}
_dual_gun_arena_uid = [None]
_old_update_dual_gun_state = [None]
_dual_gun_hook_installed = [False]
# 敌方装填“数秒”：记录每辆敌方坦克上次命中自己的时间与已测得的最短间隔
_enemy_reload_measure = {}
_enemy_reload_measure_arena = [None]
# 齐射保底阈值（秒）：同一轮齐射内的多枚炮弹（如 Y 系双管双发）命中间隔极短，
# 不是真实装填；小于该阈值的间隔直接忽略（但仍刷新计时基准）。
# 弹匣/连发/弹鼓另有各自的短装填阈值，见 getShortReloadInterval。
_ENEMY_RELOAD_VOLLEY_GUARD = 1.0
_broadcast_queue = []
_broadcast_timer = [None]
_BROADCAST_QUEUE_MAX = 2
# 等待聊天冷却后仍可发送：过期时间必须大于 5 秒聊天冷却，否则排队消息会先过期
_BROADCAST_EXPIRE_SECONDS = 6.0
_BROADCAST_LOG_COUNT = [0]
# 游戏聊天发言有 5 秒间隔限制，记录任意模组最后一次发言时间用于避让
_CHAT_SEND_INTERVAL = 5.0
_CHAT_SEND_BUFFER = 0.05
_last_chat_sent = [0.0]

# ── 特长装填估算 ──────────────────────────────────────────────
# 100% 熟练度时各特长对装填的贡献（游戏内为加法合成：reload *= 1 + Σ加成）。
# 数据来源：反编译 scripts/client/gui/shared/items_parameters/params.pyc 的
# __calcReloadTime，以及 scripts/item_defs 中各 perk 的 factorPerLevel。
_LOADER_PERK_RELOAD_BONUS = {
    'loader_desperado': -0.05,     # 破釜沉舟：血量 < 25% 触发
    'loader_melee': -0.025,        # 短兵相接：50m 内有敌方 触发
    'loader_secondChance': -0.025, # 越挫越勇：上一发未造成伤害 触发
    'loader_magMastery': -0.025,   # 熟控弹夹：仅弹匣/自动装填炮
}
_BROTHERHOOD_CREW_BONUS = 5      # 兄弟连：乘员熟练度 +5
_PERK_MELEE_RANGE_M = 50.0       # 短兵相接触发距离
_PERK_DESPERADO_HP_THRESHOLD = 0.25  # 破釜沉舟血量阈值

def _log_ensure_dir():
    d = os.path.dirname(LOG_PATH)
    if d and not os.path.exists(d):
        try:
            os.makedirs(d)
        except Exception:
            pass


def log(tag, message):
    if not _log_enabled[0]:
        return
    try:
        if _log_rotate_enabled[0]:
            now_ts = time.time()
            if now_ts - _log_start_time[0] >= LOG_ROTATE_SECONDS:
                _log_first_write[0] = True
                _log_start_time[0] = now_ts

        _log_ensure_dir()
        now = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
        line = u'[%s] [%s] %s\n' % (now, tag, message)
        mode = 'w' if _log_first_write[0] else 'a'
        with open(LOG_PATH, mode) as f:
            f.write(line.encode('utf-8'))
        if _log_first_write[0]:
            _log_first_write[0] = False
    except Exception:
        pass


def log_exc(tag):
    try:
        log(tag, u'EXCEPTION:\n' + traceback.format_exc())
    except Exception:
        pass


def log_set_enabled(v):
    _log_enabled[0] = bool(v)


def log_set_rotate_enabled(v):
    _log_rotate_enabled[0] = bool(v)


BIG_GUN_CALIBER = 160
BLACKGUN_LT_152MM_CALIBER = 152
BLACKGUN_LT_152MM_EXCLUDE_TANKS = frozenset([u'A100_T49', u'A116_XM551'])
BLACKGUN_FULLY_EXCLUDE_TANKS = frozenset()

AUTOCANNON_WINDOW_0_8 = frozenset([
    u'A187_Ares_75',
    u'A190_Ares_85',
    u'A189_Ares_90',
    u'A191_Ares_90_C',
])
AUTOCANNON_WINDOW_0_5 = frozenset([
    u'A149_AMBT',
])
AUTOCANNON_WINDOW_0_1 = frozenset([
    u'Cz33_Vz_68_Squall',
    u'Cz24_Vz_64_Blesk',
    u'Cz28_LPT_67_Selma',
    u'Cz34_Vz_71_Tesak',
])

burstCache = {}
shellImproved = {}
outgoingDamageCache = {}
incomingDamageCache = {}      # 慢装填目标：首次受击后固定 3 秒合并
incomingFastDamageCache = {}  # 快装填目标：取消 3 秒，累计到未击穿或停止开火
incomingTimerActive = False
spgDamageCache = {}
playerMaxHealth = 0
low_hp_50_used = [False]
low_hp_20_used = [False]
_last_arena_uid = [None]
# 观战队友时按车辆缓存最大血量，并记录当前追踪低血量的车辆，切换时重置状态
_vehicle_max_health = {}
low_hp_tracked_id = [None]
_blackgun_window = {'active': False,
 'attacker_id': None,
 'start_time': 0.0,
 'targets': {},
 'shot_used': None,
 'is_self': False,
 'window_secs': 60.0,
 'cb_window': None}
CONFIG_PATH = 'mods/configs/ElkRDA/ElkRDA.json'
# 包内默认配置（随 wotmod 打包），外部配置不存在时作为来源并写出到 CONFIG_PATH
_DEFAULT_CONFIG_RES_PATH = 'scripts/client/gui/mods/elk_rda/default_config.json'
_default_settings_cache = [None]
ElkRDA_settings = None
_FIELD_MAP = {
    'ammoRackBroadcastEnabled': 'announce_ammo_rack.enabled',
    'fireDamageBroadcastEnabled': 'announce_fire_damage.enabled',
    'rammingBroadcastEnabled': 'announce_ramming.enabled',
    'fallBroadcastEnabled': 'announce_fall.enabled',
    'spectator': 'spectator',
    'onlySpotted': 'only_spotted',
    'realDamageRoll': 'real_damage_roll',
    'loggingEnabled': 'logging.enabled',
    'loggingRotateEnabled': 'logging.rotate_enabled',
    'incomingEnabled': 'incoming.enabled',
    'incomingNodamageEnabled': 'incoming_nodamage.enabled',
    'outgoingEnabled': 'outgoing.enabled',
    'outgoingNodamageEnabled': 'outgoing_nodamage.enabled',
    'burstCompressionEnabled': 'burst_compression.enabled',
    'burstCompressionWindowSeconds': 'burst_compression.window_seconds',
    'announceSpgEnabled': 'announce_spg.enabled',
    'incomingBroadcastEnabled': 'announce_incoming_damage.enabled',
    'incomingBroadcastMinDamage': 'announce_incoming_damage.min_damage',
    'outgoingBroadcastEnabled': 'announce_outgoing_damage.enabled',
    'outgoingBroadcastMinDamage': 'announce_outgoing_damage.min_damage',
    'spgBroadcastEnabled': 'announce_outgoing_damage.spg_broadcast_enabled',
    'bigGunBroadcastEnabled': 'announce_outgoing_damage.big_gun_broadcast_enabled',
    'lowHealthBroadcastEnabled': 'announce_low_health.enabled',
    'lowHealthThreshold': 'announce_low_health.threshold',
    'lowHealthCriticalThreshold': 'announce_low_health.critical_threshold',
    'blackGunMinDistance': 'announce_black_gun.min_distance',
    'reloadSkill': 'reload.skill',
    'reloadRation': 'reload.ration',
}
_NUMERIC_KEYS = frozenset([
    'incomingBroadcastMinDamage',
    'outgoingBroadcastMinDamage',
    'lowHealthThreshold',
    'lowHealthCriticalThreshold',
    'burstCompressionWindowSeconds',
    'blackGunMinDistance',
])
# 浮点字段（保留 1 位小数，如乘员技能百分比）
_FLOAT_KEYS = frozenset([
    'reloadSkill',
])


def save_to_json():
    global ElkRDA_settings
    if ElkRDA_settings is None:
        return False
    try:
        d = os.path.dirname(CONFIG_PATH)
        if d and not os.path.exists(d):
            os.makedirs(d)
        with open(CONFIG_PATH, 'w') as f:
            json.dump(ElkRDA_settings, f, indent=4, ensure_ascii=False, sort_keys=True)
        return True
    except Exception:
        log_exc('SAVE')
        return False


def apply_patch(patch):
    if ElkRDA_settings is None:
        return False
    old_lang = language._normalize(ElkRDA_settings.get('language'))
    for flat, value in patch.iteritems():
        parts = flat.split('.')
        node = ElkRDA_settings
        for p in parts[:-1]:
            if p not in node or not isinstance(node[p], dict):
                node[p] = {}
            node = node[p]

        node[parts[-1]] = value

    # 语言变更：JSON 中的模板字段全部切到新语言（含已自定义的广播语句）
    if 'language' in patch:
        try:
            new_lang = language._normalize(ElkRDA_settings.get('language'))
            language.localize_settings(ElkRDA_settings, new_lang,
                                       force=(new_lang != old_lang))
        except Exception:
            log_exc('CONFIG-LANG')

    return save_to_json()


def _to_int(value, default=None):
    try:
        if isinstance(value, bool):
            if value:
                return 1
            return 0
        if isinstance(value, (int, long)):
            return int(value)
        if isinstance(value, float):
            if value != value:
                return default
            return int(round(value))
        if isinstance(value, basestring):
            value = value.strip()
            if not value:
                return default
            return int(round(float(value.replace(' ', ''))))
    except (TypeError, ValueError):
        return default
    return default


def _to_float(value):
    """转浮点并保留 1 位小数（用于乘员技能等需要小数的配置），非法值返回 None。"""
    try:
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        v = float(value)
        if v != v:
            return None
        return round(v, 1)
    except (TypeError, ValueError):
        return None


def get_default_settings():
    # 从包内 default_config.json 读取默认配置；读取失败返回空 dict（极端兜底，不静默崩溃）
    if _default_settings_cache[0] is not None:
        return _default_settings_cache[0]
    result = {}
    try:
        data = None
        try:
            data = ResMgr.openSection(_DEFAULT_CONFIG_RES_PATH)
        except Exception:
            data = None
        if data is not None:
            try:
                text = data.asString
            except Exception:
                text = data.asBinary.decode('utf-8')
            result = json.loads(text)
            log('CONFIG', u'default config loaded from package (%d keys)' % len(result))
        else:
            log('CONFIG', u'default_config.json not found in package: %s' % _DEFAULT_CONFIG_RES_PATH)
    except Exception:
        log_exc('CONFIG-DEFAULT')
    _default_settings_cache[0] = result
    return result


def loadConfig():
    global ElkRDA_settings
    default = get_default_settings()
    loaded = False
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH) as f:
                ElkRDA_settings = json.load(f)
            loaded = True
        except Exception:
            log_exc('CONFIG')

    if not loaded:
        # 外部配置不存在或无效：按客户端语言生成默认配置并写出（自动创建目录/文件）
        lang = language.get_client_language()
        ElkRDA_settings = language.get_localized_default(lang)
        language.set_language(lang)
        save_to_json()
        log('CONFIG', u'external config missing/invalid, default (%s, client=%s) written to %s' % (
            lang, language.get_client_language_code(), CONFIG_PATH))
    else:
        missing = False
        for k, v in default.iteritems():
            if k not in ElkRDA_settings:
                ElkRDA_settings[k] = v
                missing = True
            elif isinstance(v, dict) and isinstance(ElkRDA_settings.get(k), dict):
                for k2, v2 in v.iteritems():
                    if k2 not in ElkRDA_settings[k]:
                        ElkRDA_settings[k][k2] = v2
                        missing = True

        # 语言自动跟随客户端；客户端语言变化时把 JSON 里所有广播/提示模板切到新语言
        prev_lang = language._normalize(ElkRDA_settings.get('language'))
        lang = language.get_client_language()
        lang_changed = (lang != prev_lang)
        ElkRDA_settings['language'] = lang
        if language.localize_settings(ElkRDA_settings, lang, force=lang_changed):
            missing = True
        language.set_language(lang)
        log('LANG', u'client=%s -> %s (prev=%s, changed=%s)' % (
            language.get_client_language_code(), lang, prev_lang, lang_changed))
        if missing:
            save_to_json()
            log('CONFIG', u'backfilled/relocalized key(s) with %s defaults' % lang)
        log('CONFIG', u'loaded from JSON (%d top-level keys, lang=%s)' % (len(ElkRDA_settings), lang))
    try:
        log_cfg = ElkRDA_settings.get('logging') or {}
        log_set_enabled(bool(log_cfg.get('enabled', True)))
        log_set_rotate_enabled(bool(log_cfg.get('rotate_enabled', True)))
    except Exception:
        pass

    log('STARTUP', u'--- ElkRDA session start ---')


re_burst_else = re.compile('\\{if_burst\\}(.*)\\{else_burst\\}(.*)\\{end_burst\\}')
re_burst = re.compile('\\{if_burst\\}(.*)\\{end_burst\\}')
re_clip_else = re.compile('\\{if_clip\\}(.*)\\{else_clip\\}(.*)\\{end_clip\\}')
re_clip = re.compile('\\{if_clip\\}(.*)\\{end_clip\\}')
# {if_hidden}…{else_hidden}…{end_hidden}：敌方坦克当前不可见（灭点/从未点亮）
re_hidden_else = re.compile('\\{if_hidden\\}(.*)\\{else_hidden\\}(.*)\\{end_hidden\\}')
re_hidden = re.compile('\\{if_hidden\\}(.*)\\{end_hidden\\}')
re_goldshell_else = re.compile('\\{if_goldshell\\}(.*)\\{else_goldshell\\}(.*)\\{end_goldshell\\}')
re_goldshell = re.compile('\\{if_goldshell\\}(.*)\\{end_goldshell\\}')
re_penetrated_else = re.compile('\\{if_penetrated\\}(.*)\\{else_penetrated\\}(.*)\\{end_penetrated\\}')
re_penetrated = re.compile('\\{if_penetrated\\}(.*)\\{end_penetrated\\}')


def _strip_nation(name):
    """剥离 'czech:Cz34_Vz_71_Tesak' 的国家前缀 -> 'Cz34_Vz_71_Tesak'"""
    if not name:
        return name
    return name.split(':')[-1]


# ---- 阿瑞斯自动炮（热量机制，无装填） ----
ARES_NAME_KEYWORD = u'Ares'


def isAresTank(attacker):
    """判断攻击者是否为阿瑞斯自动炮坦克（名字包含 'Ares'）"""
    if attacker is None:
        return False
    try:
        vtype = attacker.get('vehicleType') if isinstance(attacker, dict) else attacker['vehicleType']
        if vtype is None:
            return False
        name = _strip_nation(vtype.type.name)
        return ARES_NAME_KEYWORD in name
    except Exception:
        return False


def _strip_ares_reload_residue(text):
    """清理阿瑞斯模板中的装填残留文字"""
    if not text:
        return text
    # 阿瑞斯没有装填概念，把各语言的"我需/约需"类前缀词清掉（保留后面的热量文本/占位符）
    for word in language.tr('ares_residue_words'):
        try:
            text = re.sub(re.escape(word) + u'\\s*', u'', text)
        except Exception:
            pass
    # 清理连续逗号/顿号
    text = re.sub(u'[\uff0c,\u3001]{2,}', u'\uff0c', text)
    # 清理逗号/顿号前的空白
    text = re.sub(u'\\s+[\uff0c,\u3001]', u'\uff0c', text)
    # 空括号（含半角）
    text = re.sub(u'[\uff08(]\\s*[\uff09)]', u'', text)
    # 尾部多余标点/空格
    text = text.rstrip(u'\uff0c,\u3001 ')
    # 连续空白压缩
    text = re.sub(u'  +', u' ', text)
    return text

# ---- 阿瑞斯热容读取 ----

def _resolve_heat_mechanic_keys():
    """
    尝试从 VehicleMechanicKeys 里找到"热量"相关枚举。
    不同版本命名可能不同，返回 (temperature_key, overheat_key)，找不到的为 None。
    """
    temperature_key = None
    overheat_key = None
    try:
        from items.vehicle_mechanics_types import VehicleMechanicKeys
    except Exception:
        log_exc('ARES-KEYS-IMPORT')
        return None, None

    for name in ('TEMPERATURE_GUN', 'GUN_TEMPERATURE', 'HEAT_GUN', 'GUN_HEAT'):
        if hasattr(VehicleMechanicKeys, name):
            temperature_key = getattr(VehicleMechanicKeys, name)
            break
    for name in ('OVERHEAT_GUN', 'GUN_OVERHEAT', 'OVERHEAT_AUTOCANNON', 'AUTOCANNON_OVERHEAT'):
        if hasattr(VehicleMechanicKeys, name):
            overheat_key = getattr(VehicleMechanicKeys, name)
            break
    if temperature_key is None and overheat_key is None:
        log(u'[ARES-KEYS] no heat/temperature mechanic key found')
    return temperature_key, overheat_key


_ARES_HEAT_KEYS = _resolve_heat_mechanic_keys()


def _safe_mech_attr(obj, name):
    """安全读取机制对象属性（property 内部可能抛异常）"""
    if obj is None:
        return None
    try:
        return getattr(obj, name, None)
    except Exception:
        return None


def _get_mechanic_component(ent, key):
    """取车辆机制组件，缺失或异常返回 None"""
    if ent is None or key is None:
        return None
    try:
        return ent.getVehicleMechanicComponent(key)
    except Exception:
        log_exc('ARES-COMP')
        return None


def _temperature_percent(comp):
    """
    TemperatureGunController -> state.currentTemperature / state.maxTemperature
    state 取不到上限时退回 getComponentParams().maxTemperature
    """
    if comp is None:
        return None

    state = None
    try:
        state = comp.getMechanicState()
    except Exception:
        log_exc('ARES-HEAT-STATE')

    params = None
    try:
        params = comp.getComponentParams()
    except Exception:
        log_exc('ARES-HEAT-PARAMS')

    current = _safe_mech_attr(state, 'currentTemperature')
    total = _safe_mech_attr(state, 'maxTemperature')
    if not total:
        total = _safe_mech_attr(params, 'maxTemperature')
    if current is None or not total:
        return None
    try:
        return max(0.0, min(100.0, float(current) / float(total) * 100.0))
    except Exception:
        return None


def getAresHeatPercentage(attackerID):
    """
    读取阿瑞斯自动炮的热容百分比 (0-100)。
    仅对玩家自己的车有效（敌方热量客户端不同步）。读取失败返回 None。

    2.4.1.1 客户端实测：
      Vehicle.getVehicleMechanicComponent(VehicleMechanicKeys.TEMPERATURE_GUN)
          -> TemperatureGunController：state.currentTemperature / state.maxTemperature
      Vehicle.getVehicleMechanicComponent(VehicleMechanicKeys.OVERHEAT_GUN)
          -> OverheatGunComponent：state.isOverheated / overheatState / overheatTimeLeft
      注意：state 上没有 tempOverheatOnThreshold（那是机制参数名，
      对应 OverheatGunComponentParams.overheatOffThreshold）。
    """
    if attackerID is None:
        return None
    BWP = BigWorld.player()
    if BWP is None or attackerID != BWP.playerVehicleID:
        return None

    temperature_key, overheat_key = _ARES_HEAT_KEYS
    if temperature_key is None and overheat_key is None:
        return None

    try:
        ent = BigWorld.entity(attackerID)
        if ent is None:
            return None

        # 1) 温度组件：可换算出精确百分比
        pct = _temperature_percent(_get_mechanic_component(ent, temperature_key))
        if pct is not None:
            return pct

        # 2) 过热组件：只有过热状态，没有温度数值
        comp = _get_mechanic_component(ent, overheat_key)
        if comp is not None:
            try:
                state = comp.getMechanicState()
            except Exception:
                state = None
                log_exc('ARES-HEAT-OVERHEAT')
            if _safe_mech_attr(state, 'isOverheated'):
                return 100.0
    except Exception:
        log_exc('ARES-HEAT')

    return None


def _format_ares_placeholder(attackerID):
    """返回阿瑞斯装填占位符文本：优先热量百分比，失败回退 ares_reload_placeholder"""
    heat_pct = getAresHeatPercentage(attackerID)
    if heat_pct is not None:
        fmt = ElkRDA_settings.get('ares_heat_format') or language.tr('ares_heat_fmt')
        try:
            return fmt % heat_pct
        except Exception:
            return language.tr('ares_heat_fmt') % heat_pct
    return ElkRDA_settings.get('ares_reload_placeholder', language.tr('ares_placeholder')) or u''


# ---- 机制增伤（蓄力/过热/推进剂） ----

def _resolve_damage_mechanic_keys():
    """机制组件的枚举键，缺失时对应项为 None"""
    try:
        from items.vehicle_mechanics_types import VehicleMechanicKeys
    except Exception:
        log_exc('MECH-KEYS-IMPORT')
        return None, None, None
    return (getattr(VehicleMechanicKeys, 'CHARGE_SHOT', None),
            getattr(VehicleMechanicKeys, 'OVERHEAT_STACKS', None),
            getattr(VehicleMechanicKeys, 'PROPELLANT_GUN', None))


_DAMAGE_MECH_KEYS = _resolve_damage_mechanic_keys()


def _get_mechanic_state(ent, key):
    """返回 (state, params)；组件或状态缺失时对应项为 None"""
    if ent is None or key is None:
        return None, None
    comp = None
    try:
        comp = ent.getVehicleMechanicComponent(key)
    except Exception:
        comp = None
    if comp is None:
        try:
            from vehicles.mechanics.mechanic_helpers import getVehicleMechanicComponent
            comp = getVehicleMechanicComponent(ent, key)
        except Exception:
            comp = None
    if comp is None:
        return None, None
    state = None
    params = None
    try:
        state = comp.getMechanicState()
    except Exception:
        pass
    try:
        params = comp.getComponentParams()
    except Exception:
        pass
    return state, params


def _static_mechanic_params(vtype, name):
    """从车辆或主炮描述中取机制参数（组件参数缺失时的兜底）"""
    for holder in (vtype, getattr(vtype, 'gun', None)):
        try:
            params_map = getattr(holder, 'mechanicsParams', None)
            if params_map:
                params = params_map.get(name)
                if params is not None:
                    return params
        except Exception:
            pass
    return None


def _read_charge_shot_factor(state, params):
    """R230 蓄力：damageFactorsPerLevel[level]"""
    if state is None:
        return None
    factors = _safe_mech_attr(params, 'damageFactorsPerLevel')
    try:
        idx = int(_safe_mech_attr(state, 'level') or 0)
    except Exception:
        return None
    if not factors:
        return None
    idx = max(0, min(idx, len(factors) - 1))
    try:
        return float(factors[idx])
    except Exception:
        return None


def _read_overheat_factor(state, params):
    """G189 过热层数：1 + dmgLevelBonus * level（满层 = dmgBonus）"""
    if state is None:
        return None
    level = _safe_mech_attr(state, 'level')
    if level is None:
        level = _safe_mech_attr(state, 'curLevel')
    bonus = _safe_mech_attr(state, 'dmgLevelBonus')
    if bonus is None and params is not None:
        total = _safe_mech_attr(params, 'dmgBonus')
        lmax = _safe_mech_attr(params, 'levelMax')
        if total is not None and lmax:
            bonus = (float(total) - 1.0) / float(lmax)
    if level is None or bonus is None:
        return None
    try:
        return 1.0 + float(bonus) * float(level)
    except Exception:
        return None


def _propellant_factor_from_charge(params, charge):
    """按绝对推进剂值在阶段内插值增伤倍率"""
    if params is None or charge is None:
        return None
    try:
        prev = 0.0
        stages = params.stages
        for stage in stages:
            max_charge = float(stage.maxCharge)
            if charge <= max_charge + 1e-6:
                limits = stage.damageFactorLimits
                lo = float(limits.minFactor)
                hi = float(limits.maxFactor)
                ratio = (float(charge) - prev) / (max_charge - prev) if max_charge > prev else 1.0
                ratio = max(0.0, min(1.0, ratio))
                return lo + (hi - lo) * ratio
            prev = max_charge
        limits = stages[-1].damageFactorLimits
        return float(limits.maxFactor)
    except Exception:
        return None


def _read_propellant_factor(state, params, shellUsed):
    """F143 推进剂：优先用最近一次射击记录的进度，避免开火后衰减低估"""
    if state is None or params is None:
        return None
    try:
        forbidden = getattr(params, 'forbiddenShells', None) or ()
        if shellUsed is not None and shellUsed.id in forbidden:
            return 1.0
    except Exception:
        pass
    try:
        last_ts = _safe_mech_attr(state, 'lastShotTimestamp')
        last_charge = _safe_mech_attr(state, 'lastShotCharge')
        max_overcharge = float(_safe_mech_attr(params, 'maxOvercharge') or 0.0)
        if last_ts and last_charge is not None and max_overcharge > 0:
            if 0 <= float(BigWorld.serverTime()) - float(last_ts) <= 2.0:
                factor = _propellant_factor_from_charge(params, float(last_charge) * max_overcharge)
                if factor is not None:
                    return factor
    except Exception:
        pass
    try:
        getter = getattr(state, 'getCurrentDamageFactor', None)
        if callable(getter):
            return float(getter())
    except Exception:
        pass
    return _propellant_factor_from_charge(params, _safe_mech_attr(state, 'currentCharge'))


def _live_mechanic_factor(ent, vtype, shellUsed):
    charge_key, overheat_key, propellant_key = _DAMAGE_MECH_KEYS
    state, params = _get_mechanic_state(ent, charge_key)
    if params is None:
        params = _static_mechanic_params(vtype, 'chargeShot')
    factor = _read_charge_shot_factor(state, params)
    if factor is not None and factor > 1.0:
        return factor

    state, params = _get_mechanic_state(ent, overheat_key)
    if params is None:
        params = _static_mechanic_params(vtype, 'overheatStacks')
    factor = _read_overheat_factor(state, params)
    if factor is not None and factor > 1.0:
        return factor

    state, params = _get_mechanic_state(ent, propellant_key)
    if params is None:
        params = _static_mechanic_params(vtype, 'propellantAfterburnerGun')
    factor = _read_propellant_factor(state, params, shellUsed)
    if factor is not None and factor > 1.0:
        return factor
    return 1.0


def _static_max_factor(vtype, shellUsed):
    """可解释伤害的静态上限（离散蓄力返回列表，连续机制返回最大倍率）"""
    discrete = None
    _, overheat_key, propellant_key = _DAMAGE_MECH_KEYS
    params = _static_mechanic_params(vtype, 'chargeShot')
    factors = _safe_mech_attr(params, 'damageFactorsPerLevel')
    if factors:
        discrete = sorted(set([float(f) for f in factors if float(f) > 1.0]))
    max_factor = 1.0
    params = _static_mechanic_params(vtype, 'overheatStacks')
    bonus = _safe_mech_attr(params, 'dmgBonus')
    if bonus is not None and float(bonus) > max_factor:
        max_factor = float(bonus)
    params = _static_mechanic_params(vtype, 'propellantAfterburnerGun')
    if params is not None and shellUsed is not None:
        try:
            forbidden = getattr(params, 'forbiddenShells', None) or ()
            if shellUsed.id not in forbidden:
                limits = params.stages[-1].damageFactorLimits
                max_factor = max(max_factor, float(limits.maxFactor))
        except Exception:
            pass
    return discrete, max_factor


def getMechanicDamageFactor(attackerID, attacker, shotUsed=None, damage=0, hitsDamage=1):
    """该发炮弹应乘的机制增伤倍率；无增伤或读取失败返回 1.0。

    蓄力(R230)/过热(G189)/推进剂(F143) 的实时状态都对全部客户端同步，
    敌我双方都能读取。若实时状态已复位（例如开火后立刻回到 0），
    再用造成的实际伤害反推一个静态可解释倍率，避免显示不可能的 +25% 以上浮动。
    """
    try:
        if attackerID is None or attacker is None:
            return 1.0
        vtype = attacker['vehicleType']
        shellUsed = shotUsed.shell if shotUsed is not None else None
        ent = BigWorld.entity(attackerID)
        if ent is not None:
            factor = _live_mechanic_factor(ent, vtype, shellUsed)
            if factor > 1.0:
                return factor
        if shellUsed is None or damage <= 0:
            return 1.0
        discrete, max_factor = _static_max_factor(vtype, shellUsed)
        if discrete is None and max_factor <= 1.0:
            return 1.0
        base = float(shellUsed.armorDamage[0]) * max(1, int(hitsDamage))
        if base <= 0:
            return 1.0
        randomization = float(getattr(shellUsed, 'damageRandomization', 0.25))
        threshold = float(damage) / (base * (1.0 + randomization))
        if threshold <= 1.0:
            return 1.0
        if discrete:
            for factor in discrete:
                if factor >= threshold - 1e-9:
                    return factor
            return discrete[-1]
        return min(max_factor, threshold)
    except Exception:
        log_exc('MECH-DMG')
        return 1.0


def getAutocannonWindow(attacker):
    """返回自动炮专属 debounce 窗口秒数，非自动炮返回 None"""
    try:
        vtype = attacker['vehicleType']
        if vtype is None:
            return None
        name = _strip_nation(vtype.type.name)
        if name in AUTOCANNON_WINDOW_0_8:
            return 0.8
        if name in AUTOCANNON_WINDOW_0_5:
            return 0.5
        if name in AUTOCANNON_WINDOW_0_1:
            return 0.1
    except Exception:
        pass
    return None


def isAutocannonTank(attacker):
    return getAutocannonWindow(attacker) is not None


def isMultiHitWeapon(attacker):
    """能一次合并多发的武器：弹匣、自动炮、弹鼓。"""
    try:
        vtype = attacker['vehicleType']
        if vtype is None:
            return False
        gun = vtype.gun
        clip = getattr(gun, 'clip', None)
        if clip and int(clip[0]) > 1:
            return True
        if isAutocannonTank(attacker):
            return True
        if 'autoreload' in getattr(gun, 'tags', ()):
            return True
        ar = getattr(gun, 'autoreload', None)
        rt = getattr(ar, 'reloadTime', None) if ar is not None else None
        if rt and len(rt) > 1:
            return True
    except Exception:
        pass
    return False


def getDualGunType(attacker):
    """基于 gun.tags 返回 'y' / 'classic' / None"""
    try:
        vtype = attacker['vehicleType']
        if vtype is None:
            return None
        gun = vtype.gun
        tags = getattr(gun, 'tags', ())
        if 'twinGun' in tags:
            return 'y'
        if 'dualGun' in tags:
            return 'classic'
    except Exception:
        log_exc('DUAL-TYPE')
    return None


def isAutoReloadGun(attacker):
    """是否为自动装填弹鼓炮（autoreload）：逐发自动装填、弹匣打空后无需手动长装填。"""
    try:
        gun = attacker['vehicleType'].gun
        # 官方判定：gun.tags 含 'autoreload'（gui.shared.items_parameters.isAutoReloadGun）
        if 'autoreload' in getattr(gun, 'tags', ()):
            return True
        # 兜底：gun.autoreload.reloadTime 至少有 2 个值才是逐发递进弹鼓；
        # 普通枪该元组只有一个默认值（等于 gun.reloadTime），不能据此判成自动装填
        ar = getattr(gun, 'autoreload', None)
        if ar is not None:
            rt = getattr(ar, 'reloadTime', None)
            if rt and len(rt) > 1:
                return True
    except Exception:
        pass
    return False


def getShortReloadInterval(attacker):
    """该炮「弹匣内短装填」的秒数上限；没有短装填返回 None。

    仅用于 isMeasuredReloadEligible 判断车型是否参与数秒：
    - 连发 burst / 弹匣 clip：burst[1] / clip[1]（弹匣内两发之间的间隔，秒）
    - 自动装填弹鼓 autoreload：gun.reloadTime（单发自动装填时间）
    有短装填的车型整辆排除在数秒之外；Y 系双管不看该值。
    """
    if attacker is None:
        return None
    try:
        gun = attacker['vehicleType'].gun
        burst = getattr(gun, 'burst', None)
        if burst and len(burst) > 1 and int(burst[0]) > 1:
            value = float(burst[1])
            if value > 0:
                return value
        clip = getattr(gun, 'clip', None)
        if clip and len(clip) > 1 and int(clip[0]) > 1:
            value = float(clip[1])
            if value > 0:
                return value
        if isAutoReloadGun(attacker):
            value = float(gun.reloadTime)
            if value > 0:
                return value
    except Exception:
        pass
    return None


def getClipCapacity(attacker):
    """该炮一个弹匣（或一组连发）的最大发数；普通单发炮返回 1，取不到返回 None。

    车辆描述符对所有客户端同步，所以敌方「一个弹匣几发」读得到；但「当前还剩几发」
    客户端拿不到，只能靠受击日志累计（见 record_enemy_reload_hit）。
    """
    if attacker is None:
        return None
    try:
        gun = attacker['vehicleType'].gun
        clip = getattr(gun, 'clip', None)
        if clip and len(clip) > 1 and int(clip[0]) > 1:
            return int(clip[0])
        burst = getattr(gun, 'burst', None)
        if burst and len(burst) > 1 and int(burst[0]) > 1:
            return int(burst[0])
        if isAutoReloadGun(attacker):
            ar = getattr(gun, 'autoreload', None)
            times = list(getattr(ar, 'reloadTime', None) or ())
            if len(times) > 1:
                return len(times)
            if clip and len(clip) > 0 and int(clip[0]) > 1:
                return int(clip[0])
        return 1
    except Exception:
        return None


def isMeasuredReloadEligible(attacker):
    """数秒只对单发炮与 Y 系双管开放，其余车型整辆排除。

    - Y 系双管（twinGun）：保留；双发极短间隔由 _ENEMY_RELOAD_VOLLEY_GUARD 过滤
    - 传统双管（dualGun）：排除
    - 弹匣 / 连发 / 自动装填弹鼓（有短装填）：排除
    - 其余单发炮：参与
    """
    if attacker is None:
        return False
    dual_type = getDualGunType(attacker)
    if dual_type == 'y':
        return True
    if dual_type == 'classic':
        return False
    return getShortReloadInterval(attacker) is None


def getAutoReloadFullReloadBase(gun):
    """自动装填弹鼓炮：空弹匣→装满的基数装填时间（秒，未乘乘员/配件/给养因子）。

    gun.autoreload.reloadTime 是「逐发递进」装填时间元组（如 Progetto 65: [5.3, 6.71, 8.15]）；
    按官方 _addAutoReload 规则，条目不足弹匣容量时用最后一发时间补齐；完整装填 = 各发之和。
    拿不到返回 None（调用方回退到 gun.reloadTime，保持旧行为）。
    """
    try:
        ar = getattr(gun, 'autoreload', None)
        if ar is None:
            return None
        times = list(getattr(ar, 'reloadTime', None) or ())
        if not times:
            return None
        clip = getattr(gun, 'clip', None)
        clip_count = int(clip[0]) if (clip and len(clip) > 0) else len(times)
        if clip_count > len(times):
            times = times + [times[-1]] * (clip_count - len(times))
        total = sum(float(t) for t in times)
        return total if total > 0 else None
    except Exception:
        log_exc('AUTORELOAD-FULL')
        return None


def getAutoReloadSingleReloadTime(attackerID, attacker):
    """自动装填弹鼓炮：实际读取到的单发装填时间（秒，已乘乘员/配件/给养/特长因子）。

    优先取游戏实时 live 值（自己车来自 ammo controller / 装填回调，即游戏 UI 显示的单发
    装填时间，逐发递进），拿不到才回退到 gun.reloadTime（单发基数）乘因子。拿不到返回 None。
    """
    try:
        gun = attacker['vehicleType'].gun
        factored, _factored_min = _applyReloadFactors(attackerID, attacker, gun.reloadTime)
        if factored is None or factored <= 0:
            return None
        live = getLiveReloadTime(attackerID)
        if live is not None and live > 0:
            return live
        return factored
    except Exception:
        log_exc('AUTORELOAD-SINGLE')
        return None


def _on_vehicle_gun_reload_time(self, vehicleID, *args, **kwargs):
    """Avatar.updateVehicleGunReloadTime 的 hook：缓存每次回调的装填参数。"""
    try:
        BWP = BigWorld.player()
        cur_uid = None
        try:
            cur_uid = BWP.arena.arenaUniqueID if BWP.arena is not None else None
        except Exception:
            pass
        if cur_uid != _live_reload_arena_uid[0]:
            _live_reload_arena_uid[0] = cur_uid
            _live_reload_cache.clear()
    except Exception:
        pass
    try:
        _live_reload_cache[vehicleID] = tuple(args)
    except Exception:
        pass
    old = _old_update_gun_reload[0]
    if old is not None:
        return old(self, vehicleID, *args, **kwargs)


def install_reload_hook():
    """安装 Avatar.updateVehicleGunReloadTime 的 hook。"""
    if _live_reload_hook_installed[0]:
        return True
    try:
        cls = getattr(Avatar, 'PlayerAvatar', None)
        if cls is None:
            for name in ('PlayerAvatar', 'AvatarPlayer', 'PlayerAvatarBase'):
                cls = getattr(Avatar, name, None)
                if cls is not None:
                    break
        if cls is None:
            log('RELOAD', u'Avatar class not found, hook skipped')
            return False
        original = getattr(cls, 'updateVehicleGunReloadTime', None)
        if original is None:
            log('RELOAD', u'%s.updateVehicleGunReloadTime not found, hook skipped'
                % getattr(cls, '__name__', '?'))
            return False
        _old_update_gun_reload[0] = original
        setattr(cls, 'updateVehicleGunReloadTime', _on_vehicle_gun_reload_time)
        _live_reload_hook_installed[0] = True
        log('RELOAD', u'hooked %s.updateVehicleGunReloadTime' % getattr(cls, '__name__', '?'))
        return True
    except Exception:
        log_exc('RELOAD-HOOK')
        return False


def _on_update_dual_gun_state(self, vehicleID, activeGun, gunStates, cooldownTimes):
    """Avatar.updateDualGunState 的 hook：缓存传统双管的炮管状态与冷却。"""
    try:
        BWP = BigWorld.player()
        cur_uid = None
        try:
            cur_uid = BWP.arena.arenaUniqueID if BWP.arena is not None else None
        except Exception:
            pass
        if cur_uid != _dual_gun_arena_uid[0]:
            _dual_gun_arena_uid[0] = cur_uid
            _dual_gun_cache.clear()
    except Exception:
        pass
    try:
        _states = tuple(gunStates) if isinstance(gunStates, (list, tuple)) else gunStates
        _cooldowns = tuple(cooldownTimes) if isinstance(cooldownTimes, (list, tuple)) else cooldownTimes
        _dual_gun_cache[vehicleID] = (activeGun, _states, _cooldowns)
    except Exception:
        pass
    old = _old_update_dual_gun_state[0]
    if old is not None:
        return old(self, vehicleID, activeGun, gunStates, cooldownTimes)


def install_dual_gun_hook():
    """安装 Avatar.updateDualGunState hook（仅传统双管，Y系 twinGun 不走这里）。"""
    if _dual_gun_hook_installed[0]:
        return True
    try:
        cls = getattr(Avatar, 'PlayerAvatar', None)
        if cls is None:
            for name in ('PlayerAvatar', 'AvatarPlayer', 'PlayerAvatarBase'):
                cls = getattr(Avatar, name, None)
                if cls is not None:
                    break
        if cls is None:
            log('DUAL', u'Avatar class not found, dual gun hook skipped')
            return False
        original = getattr(cls, 'updateDualGunState', None)
        if original is None:
            log('DUAL', u'%s.updateDualGunState not found, dual gun hook skipped'
                % getattr(cls, '__name__', '?'))
            return False
        _old_update_dual_gun_state[0] = original
        setattr(cls, 'updateDualGunState', _on_update_dual_gun_state)
        _dual_gun_hook_installed[0] = True
        log('DUAL', u'hooked %s.updateDualGunState' % getattr(cls, '__name__', '?'))
        return True
    except Exception:
        log_exc('DUAL-HOOK')
        return False


def _get_dual_gun_consts():
    """延迟导入 DUAL_GUN 常量，避免旧客户端导入失败影响整个模组。"""
    try:
        from constants import DUAL_GUN
        return DUAL_GUN
    except Exception:
        return None


def getDualGunReloadTimes(attacker):
    """传统双管（dualGun 标签）的描述符装填时间：首元素单发，末元素齐射。"""
    try:
        reload_times = tuple(attacker['vehicleType'].gun.dualGun.reloadTimes)
    except Exception:
        return None
    return reload_times if reload_times else None


def getLiveDualGunReload(vehicleID):
    """传统双管的实时装填总时长（秒），拿不到返回 None。

    数据来自 Avatar.updateDualGunState(vehicleID, activeGun, gunStates, cooldownTimes)，
    只覆盖自己/观战中的车。Y系新双管（twinGun）不走这个状态。
    """
    data = _dual_gun_cache.get(vehicleID)
    if not data:
        return None
    DUAL_GUN = _get_dual_gun_consts()
    if DUAL_GUN is None:
        return None
    activeGun, gunStates, cooldownTimes = data
    reloading = []
    for gunIndex in (DUAL_GUN.ACTIVE_GUN.LEFT, DUAL_GUN.ACTIVE_GUN.RIGHT):
        try:
            if gunStates[gunIndex] != DUAL_GUN.GUN_STATE.RELOADING:
                continue
            baseTime = float(getattr(cooldownTimes[gunIndex], 'baseTime', 0.0))
        except Exception:
            continue
        if baseTime > 0:
            reloading.append(baseTime)
    if reloading:
        # 齐射后两根炮管同时装填，各自 baseTime 已经是齐射耗时，直接取较大值
        return max(reloading)
    try:
        baseTime = float(getattr(cooldownTimes[activeGun], 'baseTime', 0.0))
        return baseTime if baseTime > 0 else None
    except Exception:
        return None


def _getAmmoReloadBase(vehicleID, is_autoreload):
    """读取客户端弹药控制器（ammo controller）的当前装填基础时长（秒）。

    这是游戏 UI 直接显示的值：autoreload 取 partially reloading clip state
    （AutoLoaderClipPresenter 的 setAutoloadBaseDuration 同源），其他取 gun reloading
    state（setShellLoadingBaseDuration 同源）。它比 updateVehicleGunReloadTime 回调缓存
    更及时——射击后弹药数变化即预测刷新，不必等服务器 reload 回调。
    仅自己车可用，拿不到返回 None。
    """
    try:
        BWP = BigWorld.player()
        if BWP is None or vehicleID != BWP.playerVehicleID:
            return None
        ammo = BWP.guiSessionProvider.shared.ammo
        getters = ('getPartiallyReloadingClipState', 'getGunReloadingState') if is_autoreload else ('getGunReloadingState',)
        for name in getters:
            try:
                state = getattr(ammo, name)()
                if state is None:
                    continue
                v = float(state.getBaseValue())
            except Exception:
                continue
            if v > 0:
                return v
    except Exception:
        pass
    return None


def getLiveReloadTime(vehicleID):
    """读取实际装填基础时长（秒），拿不到返回 None。

    来源优先级：
    1) 客户端 ammo controller 的当前装填 baseValue（与游戏 UI 同源，仅自己车）；
    2) Avatar.updateVehicleGunReloadTime(vehicleID, timeLeft, baseTime, clipTime) 回调缓存
       —— 取第 2 个参数 baseTime。**不能取 max**：timeLeft 是剩余时间、clipTime 是弹匣内
       短装填时间，装填完成时 baseTime 可能为 0/-1，取 max 会误取到 clipTime（例如把
       autoreload 的 2.5s 短装当成单发装填时间）。
    """
    is_autoreload = False
    try:
        BWP = BigWorld.player()
        if BWP is not None and BWP.arena is not None:
            is_autoreload = isAutoReloadGun(BWP.arena.vehicles.get(vehicleID))
    except Exception:
        pass
    base = _getAmmoReloadBase(vehicleID, is_autoreload)
    if base is not None:
        return base
    args = _live_reload_cache.get(vehicleID)
    if not args:
        return None
    try:
        if len(args) >= 2:
            base = float(args[1])
        else:
            base = float(args[0])
        return base if base > 0 else None
    except (TypeError, ValueError):
        return None


def _reload_setting_num(key, default):
    """读取 reload 段数值配置，兼容旧版布尔值（True=默认档位，False=无）。"""
    try:
        cfg = ElkRDA_settings.get('reload') or {}
        v = cfg.get(key, default)
        if isinstance(v, bool):
            return float(default) if v else 0.0
        v = float(v)
        if v != v:
            return 0.0
        return v if v > 0 else 0.0
    except (TypeError, ValueError):
        return float(default)


def _applyReloadFactors(attackerID, attacker, base):
    """对装填基数 base 应用乘员技能/配件/给养/特长因子，返回 (reload, reload_min)。

    乘员技能百分比由玩家在设置里自定（默认 100%，精确到 0.1），不再写死；
    通风/输弹按玩家选择的档位（白/红/紫）加成，大补给固定 +10% 乘员技能。
    与 formatMessage 的因子管线保持一致，供 formatMessage 与黑枪检测窗口共用，
    保证「显示的装填值」和「黑枪窗口计时」口径统一。任一环节异常时回退原值。
    """
    try:
        perk_factor_sum = 0.0
        perk_brotherhood = False
        try:
            perk_factor_sum, perk_brotherhood = _calc_perk_reload_factor(attackerID, attacker)[:2]
        except Exception:
            log_exc('PERK')
        attackerTags = attacker['vehicleType'].type.tags
        reload = reload_min = float(base)
        # 乘员技能百分比：玩家自定，默认 100%，精确到 0.1，限制在 0~150 之间
        crew_skill = _reload_setting_num('skill', 100.0)
        crew_skill = max(0.0, min(150.0, crew_skill))
        # 通风/输弹：玩家选择的档位（0=不带），白 5/10、红 7.5/12.5、紫 8.5/13.5 等
        vent_bonus = _reload_setting_num('ventilation', 5.0)
        rammer_bonus = _reload_setting_num('rammer', 10.0)
        has_vent = not attackerTags.isdisjoint(('improvedVentilation_class1_user',
                                                'improvedVentilation_class2_user',
                                                'improvedVentilation_class3_user'))
        has_rammer = not attackerTags.isdisjoint(('tankRammer_class1_user', 'tankRammer_class2_user'))
        # 满配基准（用于 reload_min）：满技能 100 + 兄弟连 + 大补给 10 + 顶级通风 8.5
        loader_skill_max = 100.0 + _BROTHERHOOD_CREW_BONUS + 10.0 + (8.5 if has_vent else 0.0)
        loader_skill = crew_skill
        if perk_brotherhood or ElkRDA_settings['reload'].get('brothers_in_arms'):
            loader_skill += _BROTHERHOOD_CREW_BONUS
        if ElkRDA_settings['reload'].get('ration'):
            loader_skill += 10
        if has_vent:
            loader_skill += vent_bonus
        loader_commander = 0
        loader_other = 0
        for role in attacker['vehicleType'].type.crewRoles:
            if role[0] == 'commander':
                if 'loader' in role:
                    loader_commander += 1
            elif 'loader' in role:
                loader_other += 1
        loader_bonus = (loader_commander + 1.1 * loader_other) / (loader_commander + loader_other)
        loader_skill_max *= loader_bonus
        loader_skill *= loader_bonus
        reload_min *= 0.875 / (0.00375 * loader_skill_max + 0.5)
        reload *= 0.875 / (0.00375 * loader_skill + 0.5)
        if has_rammer:
            reload_min *= 0.865
            if rammer_bonus > 0:
                reload *= (1.0 - min(rammer_bonus, 50.0) / 100.0)
        if perk_factor_sum != 0.0:
            reload *= (1.0 + perk_factor_sum)
            reload_min *= (1.0 + perk_factor_sum)
        return reload, reload_min
    except Exception:
        log_exc('RELOAD-FACTOR')
        b = float(base)
        return b, b


def getEffectiveReload(attackerID, is_self=False):
    """返回攻击者的有效装填秒数（用于黑枪检测窗口计时）。

    - 传统双管 classic：单发装填基准 gun.dualGun.reloadTimes[0]（应用因子后）
    - 普通枪（弹鼓不再特殊处理，同普通枪）：is_self 且自身车辆有 live 实时值时用 live，
      否则 gun.reloadTime 应用因子
    拿不到返回 None（调用方回退到默认窗口）。
    """
    try:
        BWP = BigWorld.player()
        attacker = BWP.arena.vehicles.get(attackerID)
        if attacker is None:
            return None
        gun_descr = attacker['vehicleType'].gun
        dual_type = getDualGunType(attacker)
        reload_source = gun_descr.reloadTime
        if dual_type == 'classic':
            dual_reloads = getDualGunReloadTimes(attacker)
            if dual_reloads:
                reload_source = dual_reloads[0]
        reload, _reload_min = _applyReloadFactors(attackerID, attacker, reload_source)
        # 自身车辆有 live 实时值时用 live（游戏 UI 同源，已含配件/乘员技能），
        # 直接采用，不做范围过滤，避免估算偏差把真值排除
        if dual_type is None and is_self and attackerID == BWP.playerVehicleID:
            live = getLiveReloadTime(attackerID)
            if live is not None and live > 0:
                reload = live
        return reload
    except Exception:
        log_exc('EFF-RELOAD')
        return None


def getBlackGunReload(attackerID, is_self=False):
    """返回黑枪检测窗口使用的装填秒数（窗口会在此基础上再加 2.5s 缓冲）。

    - 自动炮/连发（burst）：短装填 burst[1]（机械装填，不受乘员/配件因子影响）
    - 弹匣/弹鼓（clip）：短装填 clip[1]（机械装填，不受乘员/配件因子影响）
    - 其余（普通单发炮、双管等）：沿用 getEffectiveReload（含自己车 live 与因子）
    弹匣、弹鼓、自动炮都只把 2.5s 缓冲加在短装填上，不加到完整装填（整匣/整鼓）上。
    """
    try:
        BWP = BigWorld.player()
        attacker = BWP.arena.vehicles.get(attackerID)
        if attacker is not None:
            gun = attacker['vehicleType'].gun
            if getDualGunType(attacker) is None:
                burst = getattr(gun, 'burst', None)
                if burst and len(burst) > 1 and int(burst[0]) > 1:
                    value = float(burst[1])
                    if value > 0:
                        return value
                clip = getattr(gun, 'clip', None)
                if clip and len(clip) > 1 and int(clip[0]) > 1:
                    value = float(clip[1])
                    if value > 0:
                        return value
    except Exception:
        log_exc('BLACKGUN-RELOAD')
    return getEffectiveReload(attackerID, is_self)


# ---- 实测装填（数秒）开关 ----

def isMeasuredReloadEnabled():
    """实测装填是否可用：配置开启 + 已勾选责任确认（责任确认即功能开关）。"""
    try:
        section = (ElkRDA_settings or {}).get('measured_reload') or {}
        return bool(section.get('enabled')) and bool(section.get('consent'))
    except Exception:
        return False


# ---- 敌方装填“数秒” ----

def _enemy_reload_check_arena():
    """换场时清空数秒记录"""
    try:
        arena_uid = BigWorld.player().arena.arenaUniqueID
    except Exception:
        return
    if _enemy_reload_measure_arena[0] != arena_uid:
        _enemy_reload_measure_arena[0] = arena_uid
        _enemy_reload_measure.clear()


def record_enemy_reload_hit(attackerID):
    """敌方命中自己时调用：用两次命中间隔数秒，修正敌方装填显示。

    只对单发炮与 Y 系双管生效；弹匣/连发/弹鼓/传统双管整辆排除，不记录也不显示。
    - 每一次命中都重新计时：无论本次结果如何，下一次间隔都从这一发算起
    - 弹匣容量读自车辆描述符；本弹匣已打出几发靠受击日志累计（只统计打中自己的命中，
      打偏会漏计，所以只有「已见发数达到容量」才算确认打空）
    - 间隔与短装填相当（弹匣内补射/齐射）：记一发，放弃本次计时并重新计时
    - 弹匣未打空时的长间隔：只是停顿，不是完整装填，记一发并重新计时
    - 确认打空后：该间隔就是完整装填，采用实测值
    - 普通单发炮（容量 1）与 Y 系双管：仍按「间隔小于估算值才采用」处理
    """
    if attackerID is None:
        return
    try:
        _enemy_reload_check_arena()
        now = BigWorld.serverTime()
        attacker = None
        try:
            attacker = BigWorld.player().arena.vehicles.get(attackerID)
        except Exception:
            attacker = None
        if not isMeasuredReloadEligible(attacker):
            _enemy_reload_measure.pop(attackerID, None)
            return
        entry = _enemy_reload_measure.get(attackerID)
        if entry is None or entry.get('last') is None:
            _enemy_reload_measure[attackerID] = {'last': now, 'value': None, 'shots': 1}
            log('MEASURE', u'开始计时：attacker=%s t=%s（等待下一次命中比对）'
                % (attackerID, now))
            return
        elapsed = float(now) - float(entry['last'])
        if elapsed <= 0:
            log('MEASURE', u'间隔异常 %.2fs（attacker=%s），忽略本次'
                % (elapsed, attackerID))
            return
        # 每一次命中都重新计时：无论本次是否采用，下一次间隔都从这一发算起
        entry['last'] = now
        short = getShortReloadInterval(attacker)
        capacity = getClipCapacity(attacker)
        shots = int(entry.get('shots') or 1)
        # 齐射内极短间隔（含 1.5 倍以内延迟）不是完整装填：
        # 放弃本次计时并重新计时，让下一次长间隔从这一发算起
        is_short = False
        if short is not None:
            short_guard = short * 1.5
            if short_guard < _ENEMY_RELOAD_VOLLEY_GUARD:
                short_guard = _ENEMY_RELOAD_VOLLEY_GUARD
            if elapsed < short_guard:
                is_short = True
                log('MEASURE', u'间隔 %.2fs 与短装填 %.2fs 相当，放弃本次计时并重新计时（attacker=%s）'
                    % (elapsed, short, attackerID))
        elif elapsed < _ENEMY_RELOAD_VOLLEY_GUARD:
            is_short = True
            log('MEASURE', u'齐射内命中：间隔 %.2fs < %.1fs，放弃本次计时并重新计时（attacker=%s）'
                % (elapsed, _ENEMY_RELOAD_VOLLEY_GUARD, attackerID))
        if is_short:
            if capacity and capacity > 1:
                shots = min(shots + 1, capacity)
                entry['shots'] = shots
                log('MEASURE', u'本弹匣已见 %d/%d 发，剩余约 %d 发（attacker=%s）'
                    % (shots, capacity, capacity - shots, attackerID))
            return
        estimate = getEffectiveReload(attackerID, is_self=False)
        if estimate is None or estimate <= 0:
            log('MEASURE', u'间隔 %.2fs，但估算装填取不到，跳过（attacker=%s）'
                % (elapsed, attackerID))
            return
        # 能走到这里的只有单发炮与 Y 系双管（其他车型已在入口排除）
        if capacity and capacity > 1:
            if shots < capacity:
                # 弹匣里还有弹：这个长间隔只是停顿，不是完整装填
                shots = min(shots + 1, capacity)
                entry['shots'] = shots
                log('MEASURE', u'间隔 %.2fs 但弹匣未打空（已见 %d/%d 发，剩余约 %d 发），不是完整装填，放弃本次计时并重新计时（attacker=%s）'
                    % (elapsed, shots, capacity, capacity - shots, attackerID))
                return
            # 已确认打空：这一发之后的间隔就是完整装填，实测值直接采用
            # （保留 1.5 倍上限，避免对方打空后故意延迟开火把显示值撑大）
            entry['shots'] = 1
            if elapsed <= estimate * 1.5:
                entry['value'] = elapsed
                log('MEASURE', u'弹匣已打空（%d/%d 发），间隔 %.2fs 为完整装填，采用实测（attacker=%s）'
                    % (capacity, capacity, elapsed, attackerID))
            else:
                log('MEASURE', u'弹匣已打空，但间隔 %.2fs 超过估算 %.2fs 的 1.5 倍，疑似延迟开火，不采用（attacker=%s）'
                    % (elapsed, estimate, attackerID))
            return
        if elapsed < estimate:
            entry['value'] = elapsed
            log('MEASURE', u'比对采用：实测 %.2fs < 估算 %.2fs，更新显示（attacker=%s）'
                % (elapsed, estimate, attackerID))
        else:
            log('MEASURE', u'比对不采用：实测 %.2fs >= 估算 %.2fs，沿用估算（attacker=%s）'
                % (elapsed, estimate, attackerID))
    except Exception:
        log_exc('ENEMY-RELOAD-MEASURE')


def getEnemyReloadMeasured(attackerID):
    """返回已数秒得到的敌方装填秒数；没有有效数秒返回 None（调用方用估算值）"""
    try:
        _enemy_reload_check_arena()
        entry = _enemy_reload_measure.get(attackerID)
        if entry is None:
            return None
        value = entry.get('value')
        if value is None or value <= 0:
            return None
        return float(value)
    except Exception:
        return None


def formatMessage(pattern, attackerID, defenderID, damage, hitsDamage, hitsTotal, shotUsed,
                  extraSubst = None, localHint = False, gunInstallationIndex = None,
                  dirVehicleID = None):
    shellUsed = shotUsed.shell if shotUsed is not None else None
    BWP = BigWorld.player()
    BWPA = BWP.arena
    if attackerID is not None:
        attacker = BWPA.vehicles.get(attackerID)
        attackerTags = attacker['vehicleType'].type.tags
        attackerClass = tuple(vehicles.VEHICLE_CLASS_TAGS & attackerTags)[0]
    else:
        attacker = attackerTags = attackerClass = None
    defender = BWPA.vehicles.get(defenderID)
    defenderClass = tuple(vehicles.VEHICLE_CLASS_TAGS & defender['vehicleType'].type.tags)[0]
    if shellUsed is not None:
        # 机制增伤（蓄力/过热/推进剂）会把实际伤害抬到基础均值之上；
        # 浮动必须相对「加持后的伤害基准」计算，否则会被误显示成 +25% 以上。
        damage_factor = 1.0
        if not (extraSubst and extraSubst.get('death_kind')):
            damage_factor = getMechanicDamageFactor(attackerID, attacker, shotUsed, damage, hitsDamage)
        damage_base = shellUsed.armorDamage[0] * hitsDamage * damage_factor
        damage_percent = (damage - damage_base) / damage_base if damage_base > 0 else 0
        if not ElkRDA_settings.get('real_damage_roll', False):
            damage_percent = min(shellUsed.damageRandomization, max(damage_percent, -shellUsed.damageRandomization))
        elif damage_percent < -1.0:
            damage_percent = -1.0
    else:
        damage_base = damage_percent = None

    dual_type = None
    if attackerID is not None:
        dual_type = getDualGunType(attacker)

    # 热量只有玩家自己的车会同步到客户端，敌方/观战车辆读不到温度。
    # 对敌方阿瑞斯显示 [热量机制] 占位符没有意义，回退到装填估算。
    is_ares = (attackerID is not None
               and attackerID == BWP.playerVehicleID
               and isAresTank(attacker))

    live = None
    dual_live = None
    dual_reloads = None
    # 炮位：None/0=主炮；其他=辅助武器/同轴火箭发射器等特殊武器（装填独立于主炮）
    install_gun = None
    try:
        if attackerID is not None and gunInstallationIndex is not None and int(gunInstallationIndex) != 0:
            _slots = getattr(attacker['vehicleType'], 'gunInstallations', None) or ()
            _idx = int(gunInstallationIndex)
            if 0 <= _idx < len(_slots):
                install_gun = getattr(_slots[_idx], 'gun', None)
    except Exception:
        install_gun = None
    if attackerID is not None:
        gun_descr = install_gun if install_gun is not None else attacker['vehicleType'].gun
        reload_source = gun_descr.reloadTime
        if install_gun is not None:
            dual_type = None
        is_autoreload = False if install_gun is not None else isAutoReloadGun(attacker)
        if dual_type == 'classic':
            # 传统双管的装填基准不是 gun.reloadTime，而是 gun.dualGun.reloadTimes
            dual_reloads = getDualGunReloadTimes(attacker)
            if dual_reloads:
                reload_source = dual_reloads[0]
        elif is_autoreload:
            # 自动装填弹鼓炮：gun.reloadTime 是「单发」自动装填时间，
            # 完整装填（空弹匣→装满）= 逐发递进时间之和，必须用它作装填基准
            full_base = getAutoReloadFullReloadBase(gun_descr)
            if full_base is not None:
                reload_source = full_base
        # 因子管线（乘员技能/配件/给养/特长）抽到 _applyReloadFactors，
        # 与 getEffectiveReload 共用，保证显示值与黑枪窗口计时口径一致
        if install_gun is not None:
            # 特殊武器的装填独立于主炮：直接用它自己的 reloadTime，
            # 不套主炮的乘员/输弹/通风因子
            reload = reload_base = reload_min = float(reload_source)
        else:
            reload, reload_min = _applyReloadFactors(attackerID, attacker, reload_source)
            reload_base = reload_source

        if attackerID == BWP.playerVehicleID:
            live = getLiveReloadTime(attackerID)
            # 一次性诊断（每场一条）：记录自己车装填值的来源，便于核对与游戏显示的差异
            try:
                dbg_key = (BWP.arena.arenaUniqueID, 0)
                if _reload_dbg_seen[0] != dbg_key:
                    _reload_dbg_seen[0] = dbg_key
                    log('RELOAD-CHK', u'%s live=%s est=%.2f' % (
                        attacker['vehicleType'].type.shortUserString,
                        ('None' if live is None else '%.2f' % live),
                        reload if reload is not None else -1.0))
            except Exception:
                pass

        if dual_type == 'classic' and attackerID == BWP.playerVehicleID:
            dual_live = getLiveDualGunReload(attackerID)

        if dual_type is None:
            # 自己车的 live 来自游戏 ammo controller 的当前装填 baseValue（与游戏 UI 显示的
            # 最终装填时间同源，已含配件/乘员技能），或回调的 baseTime。这就是游戏里显示的
            # 那个数，直接采用，不再做「估算值 ±3倍」范围过滤——否则当配置的乘员/配件与实际
            # 不符时，估算会偏大（如 21s vs 实际 20s），真值反而被排除。
            # autoreload 例外：它的 live 只是「当前这一发」的单发时间，不能当完整装填显示。
            if live is not None and not is_autoreload and install_gun is None:
                reload = live
        elif dual_type == 'classic':
            # 传统双管只认 updateDualGunState 的服务器冷却值；
            # updateVehicleGunReloadTime 里可能混入换炮管冷却，不能用。
            if dual_live is not None and 0.3 * reload <= dual_live <= 3.0 * reload:
                reload = dual_live

        if dual_type is None and is_autoreload:
            # 自动装填弹鼓炮：广播/提示里的「所需装填时间」= 实际射击发数 × 单发装填时间，
            # 而不是整个弹匣的完整装填。单发时间取实际读取到的 live 值（逐发递进），
            # 拿不到回退因子后的 gun.reloadTime。hitsTotal 即本波实际射击发数。
            n = hitsTotal if (hitsTotal is not None and hitsTotal > 0) else 1
            try:
                single = getAutoReloadSingleReloadTime(attackerID, attacker)
                if single is not None and single > 0:
                    reload = n * single
                    reload_base = reload
                    reload_min = reload
            except Exception:
                log_exc('AUTORELOAD-DISPLAY')
    else:
        reload = reload_base = reload_min = None

    # 敌方装填“数秒”实测值：仅用于本地提示，不进入团队广播。
    # 只有单发炮与 Y 系双管会产生实测值，其他车型在记录端整辆排除。
    _main_installation = True
    try:
        _main_installation = gunInstallationIndex is None or int(gunInstallationIndex) == 0
    except Exception:
        _main_installation = True
    if (localHint and isMeasuredReloadEnabled() and attackerID is not None
            and attackerID != BWP.playerVehicleID
            and _main_installation):
        # 特殊武器（辅助武器/同轴火箭发射器等）的装填独立于主炮，不能套用主炮的数秒
        measured = getEnemyReloadMeasured(attackerID)
        if measured is not None:
            reload = reload_base = reload_min = measured
            log('MEASURE', u'本地提示采用实测装填 %.2fs（attacker=%s）'
                % (measured, attackerID))

    # {if_burst} 只给真正的连发/自动炮用。
    # 单发炮或弹匣炮在 3 秒累积窗口里打出两发以上时 hitsTotal 也会 > 1，
    # 若按 hitsTotal 判断就会错误带出"命中 N 发 / 全部击穿"这类连发字段。
    is_burst_weapon = (hitsTotal > 1 and attackerID is not None
                       and isMultiHitWeapon(attacker))

    pattern = re_burst_else.sub('\\1' if is_burst_weapon else '\\2', pattern)
    pattern = re_burst.sub('\\1' if is_burst_weapon else '', pattern)
    clip_gun = attackerID is not None and install_gun is None and _is_clip_gun(attacker)
    gold_shell = (attackerID is not None and shellUsed is not None
                  and shellImproved.get(shellUsed.id, False))
    pattern = re_clip_else.sub('\\1' if clip_gun else '\\2', pattern)
    pattern = re_clip.sub('\\1' if clip_gun else '', pattern)
    pattern = re_goldshell_else.sub('\\1' if gold_shell else '\\2', pattern)
    pattern = re_goldshell.sub('\\1' if gold_shell else '', pattern)
    isPenetrated = damage > 0
    pattern = re_penetrated_else.sub('\\1' if isPenetrated else '\\2', pattern)
    pattern = re_penetrated.sub('\\1' if isPenetrated else '', pattern)

    # 普通坦克位置格子提示已移除：hidden_dir 恒为空（仅保留火炮 $spg_dir 路径）。
    hidden_dir = u''
    pattern = re_hidden_else.sub('\\2', pattern)
    pattern = re_hidden.sub('', pattern)
    _has_hidden_placeholder = u'$hidden_dir' in pattern
    pattern = Template(pattern)
    subst = {'a_name': '?',
     'a_tank': '?',
     'a_tank_short': '?',
     'a_tankclass': '?',
     'a_tankclass_color': u'#FFFFFF',
     'a_tankclass_name': '?',
     'a_tier': '?',
     'a_health': '?',
     'a_health_max': '?',
     'd_name': defender['name'],
     'd_tank': defender['vehicleType'].type.userString,
     'd_tank_short': defender['vehicleType'].type.shortUserString,
     'd_tankclass': defenderClass,
     'd_tankclass_color': ElkRDA_settings['tankclass_color'][defenderClass],
     'd_tankclass_name': ElkRDA_settings['tankclass_name'][defenderClass],
     'd_tier': str(defender['vehicleType'].level),
     'd_health': '{0:4d}'.format(int(getVehicleHealth(defenderID))),
     'd_health_max': '{0:4d}'.format(defender['vehicleType'].maxHealth),
     'damage': '{0:4d}'.format(damage),
     'damage_roll': '?.??%',
     'penetration_min': '?',
     'penetration_avg': '?',
     'penetration_max': '?',
     'burst_damage': '{0:2d}'.format(hitsDamage),
     'burst_total': '{0:2d}'.format(hitsTotal),
     'burst_pen_text': (language.tr('burst_all_pen') if hitsDamage == hitsTotal and hitsTotal > 0
                        else (language.tr('burst_none_pen') if hitsDamage == 0
                              else language.tr('burst_some_pen', hitsDamage))),
     'reload': '?',
     'reload_base': '?',
     'reload_min': '?',
     'reload_salvo': '?',
     'reload_display': '?',
     'shot_delay': '?',
     'shelltype': shellUsed.kind if shellUsed is not None else '?',
     'shelltype_color': ElkRDA_settings['shelltype_color'][shellUsed.kind] if shellUsed is not None else u'#FFFFFF',
     'shelltype_name': ElkRDA_settings['shelltype_name'][shellUsed.kind] if shellUsed is not None else language.tr('unknown'),
     'shell_damage_avg': str(int(round(shellUsed.armorDamage[0]))) if shellUsed is not None else language.tr('unknown'),
     'target_count': '1',
     'attacker_count': '1',
     'window_secs': '15',
     'hidden_dir': hidden_dir}
    if extraSubst:
        subst.update(extraSubst)
    if attackerID:
        subst.update({
            'a_name': attacker['name'],
            'a_tank': attacker['vehicleType'].type.userString,
            'a_tank_short': attacker['vehicleType'].type.shortUserString,
            'a_tankclass': attackerClass,
            'a_tankclass_color': ElkRDA_settings['tankclass_color'][attackerClass],
            'a_tankclass_name': ElkRDA_settings['tankclass_name'][attackerClass],
            'a_tier': str(attacker['vehicleType'].level),
            'a_health': '{0:4d}'.format(int(getVehicleHealth(attackerID))),
            'a_health_max': '{0:4d}'.format(attacker['vehicleType'].maxHealth),
            'damage_roll': '{0:+.2%}'.format(damage_percent) if damage_percent is not None else '?.??%',
            'penetration_min': shotUsed.piercingPower[0] - shotUsed.piercingPower[0] * shellUsed.piercingPowerRandomization if shotUsed is not None else '?',
            'penetration_avg': shotUsed.piercingPower[0] if shotUsed is not None else '?',
            'penetration_max': shotUsed.piercingPower[0] + shotUsed.piercingPower[0] * shellUsed.piercingPowerRandomization if shotUsed is not None else '?',
        })

        # 敌方炮弹来向格子（shotTracer 配对后得到；无记录时用占位文本）
        spg_dir = language.tr('spg_dir_unknown')
        try:
            from gui.mods.elk_rda import spg_direction
            cell = spg_direction.getDirectionCell(attackerID)
            if cell:
                spg_dir = cell
        except Exception:
            pass
        subst['spg_dir'] = spg_dir

        if is_ares:
            # 阿瑞斯：优先显示热量百分比，失败回退占位文本
            heat_text = _format_ares_placeholder(attackerID)
            subst.update({
                'reload': heat_text,
                'reload_base': heat_text,
                'reload_min': heat_text,
                'reload_salvo': heat_text,
                'reload_display': heat_text,
                'shot_delay': heat_text,
            })
        else:
            subst.update({
                'reload': '{0:3.2f}s'.format(reload),
                'reload_base': '{0:3.2f}s'.format(reload_base),
                'reload_min': '{0:3.2f}s'.format(reload_min),
                'shot_delay': '{0:3.2f}s'.format(_get_clip_shot_delay(attacker, reload_base)),
            })

            if dual_type is not None:
                if dual_type == 'y':
                    full_reload = live if (live is not None and 0.3 * reload <= live <= 3.0 * reload) else reload * 2
                    subst['reload_salvo'] = '{0:3.2f}s'.format(full_reload)
                    subst['reload_display'] = '{0:3.2f}s'.format(full_reload)
                else:
                    # 传统双管统一显示「单发装填 / 双发装填（单发 x2）」
                    single_reload = reload
                    salvo_reload = reload * 2
                    reload_pair = '{0:3.2f}s / {1:3.2f}s'.format(single_reload, salvo_reload)
                    subst['reload'] = reload_pair
                    subst['reload_salvo'] = '{0:3.2f}s'.format(salvo_reload)
                    subst['reload_display'] = reload_pair
            else:
                subst['reload_salvo'] = subst.get('reload', '?')
                subst['reload_display'] = subst.get('reload', '?')

    suppress_damage_roll = (hitsTotal > 1) or (attacker is not None and isAutocannonTank(attacker))
    if suppress_damage_roll:
        subst['damage_roll'] = u''

    result = pattern.safe_substitute(subst)
    # 本地提示没有格子记录时，去掉模板留下的空括号（【】/[]）
    if localHint and _has_hidden_placeholder and not hidden_dir:
        result = re.sub(u'【\\s*】', u'', result)
        result = re.sub(u'\\[\\s*\\]', u'', result)
    # 诊断（临时）：替换后残留的占位符 / 条件标记
    try:
        _resid = re.findall(u'\\$[A-Za-z_][A-Za-z0-9_]*|\\{[a-z_]+\\}', result)
        if _resid:
            log('DIAG-TPL', u'residual=%s attacker=%s defender=%s dmg=%s hits=%s/%s hidden=%r'
                % (u','.join(_resid[:8]), attackerID, defenderID, damage, hitsDamage, hitsTotal,
                   locals().get('hidden_dir')))
    except Exception:
        pass
    if suppress_damage_roll:
        result = re.sub(u'[\uff08(]\\s*[\uff09)]', u'', result)

    if is_ares and ElkRDA_settings.get('ares_cleanup_residue', True):
        result = _strip_ares_reload_residue(result)

    return result


def showMessage(message):
    MessengerEntry.g_instance.gui.addClientMessage(message)


def getVehicleHealth(vehicleID):
    vehicle = BigWorld.entity(vehicleID)
    if vehicle is not None:
        if hasattr(vehicle, 'health'):
            return max(int(vehicle.health), 0)
        max_health = getattr(vehicle, 'maxHealth', None)
        if max_health is not None:
            return max(int(max_health), 0)
    vehicle = BigWorld.player().arena.vehicles.get(vehicleID)
    if vehicle is not None:
        try:
            health = vehicle.get('health')
            if health is not None:
                return max(int(health), 0)
        except Exception:
            pass
        try:
            return max(int(vehicle['vehicleType'].maxHealth), 0)
        except Exception:
            pass
    return 0


def isVehicleSpotted(vehicleID):
    vehicle = BigWorld.entity(vehicleID)
    return vehicle is not None and vehicle.isStarted or vehicleID in BigWorld.player().arena.positions


def isShellImproved(nationID, shellID):
    import ResMgr, nations
    from items import _xml
    improved = False
    xmlPath = ITEM_DEFS_PATH + 'vehicles/' + nations.NAMES[nationID] + '/components/shells.xml'
    for name, subsection in ResMgr.openSection(xmlPath).items():
        if name == 'icons':
            continue
        xmlCtx = (None, xmlPath + '/' + name)
        if _xml.readInt(xmlCtx, subsection, 'id', 0, 65535) == shellID:
            improved = 'gold' in _xml.readPrice(xmlCtx, subsection, 'price') or subsection.readBool('improved', False)
            break

    ResMgr.purge(xmlPath, True)
    return improved


def isPlayerSPG(attacker):
    try:
        tags = attacker['vehicleType'].type.tags
        level = attacker['vehicleType'].level
        return 'SPG' in tags and 6 <= level <= 10
    except Exception:
        return False


def isBigGunTank(attacker, shotUsed):
    try:
        tags = attacker['vehicleType'].type.tags
        if 'SPG' in tags:
            return False
        if shotUsed is None:
            return False
        return shotUsed.shell.caliber >= BIG_GUN_CALIBER
    except Exception:
        return False


def _isEnemyAttacker(attackerID):
    BWP = BigWorld.player()
    attacker = BWP.arena.vehicles.get(attackerID)
    if attacker is None:
        return False
    try:
        return attacker['team'] != BWP.team
    except Exception:
        return False


def _getSpectatorPrefix():
    BWP = BigWorld.player()
    if not ElkRDA_settings.get('spectator', False):
        return u''
    if BWP.isVehicleAlive:
        return u''
    spectatedID = BWP.inputHandler.ctrl.curVehicleID if hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
    if spectatedID is None:
        return u''
    specVehicle = BWP.arena.vehicles.get(spectatedID)
    if specVehicle is None:
        return u''
    try:
        return language.tr('spectator_prefix', specVehicle['vehicleType'].type.userString)
    except Exception:
        return language.tr('spectator_prefix_short')


def _getVehiclePos2D(vehicleID):
    ent = BigWorld.entity(vehicleID)
    if ent is not None:
        try:
            p = ent.position
            return (p.x, p.z)
        except Exception:
            pass

    try:
        pdata = BigWorld.player().arena.positions.get(vehicleID)
    except Exception:
        pdata = None

    if pdata:
        try:
            p = pdata[0]
            return (p.x, p.z)
        except Exception:
            pass


def _get_controlled_vehicle_entity():
    """返回当前操控/观战的战斗车辆实体：活着时是自己，死后跟随队友时是队友。
    自由视角或非战斗状态返回 None。全部调用已做兜底。"""
    BWP = BigWorld.player()
    if BWP is None:
        return None
    ent = None
    try:
        ent = BWP.getVehicleAttached()
    except Exception:
        ent = None
    if ent is not None:
        return ent
    try:
        ctrl = getattr(BWP, 'inputHandler', None)
        ctrl = getattr(ctrl, 'ctrl', None) if ctrl is not None else None
        vid = getattr(ctrl, 'curVehicleID', None) if ctrl is not None else None
        if vid is not None:
            return BigWorld.entity(vid)
    except Exception:
        pass
    return None


def _get_active_perk_skill_names(vehicle_entity):
    """从车辆实体的 .perks 读取当前 ACTIVE 的特长，返回技能名集合。
    无法读取敌方/非观战车辆的 .perks，仅对当前操控/观战车辆有效。"""
    result = set()
    if vehicle_entity is None:
        return result
    try:
        perks = getattr(vehicle_entity, 'perks', None)
    except Exception:
        return result
    if not perks:
        return result
    try:
        from items import tankmen
        cfg = tankmen.getSkillsConfig()
        vse_map = getattr(cfg, 'vsePerkToSkill', None) or {}
    except Exception:
        return result
    ACTIVE = 1
    try:
        from items.components.perks_constants import PerkState
        ACTIVE = getattr(PerkState, 'ACTIVE', 1)
    except Exception:
        pass
    try:
        for perk in perks:
            try:
                if not isinstance(perk, dict):
                    continue
                if perk.get('state') != ACTIVE:
                    continue
                pid = perk.get('perkID')
                if pid is None:
                    continue
                sname = vse_map.get(pid)
                if sname:
                    result.add(sname)
            except Exception:
                continue
    except Exception:
        pass
    return result


def _is_clip_gun(attacker):
    try:
        return attacker['vehicleType'].gun.clip[0] > 1
    except Exception:
        return False


def _get_clip_shot_delay(attacker, reload_base):
    try:
        clip = attacker['vehicleType'].gun.clip
        if clip and len(clip) > 1 and clip[0] > 1:
            return clip[1]
    except Exception:
        pass
    return reload_base


def _enemy_desperado_active(attackerID, attacker):
    """敌方启发式：血量 < 25% 时视为破釜沉舟已触发。"""
    try:
        hp = getVehicleHealth(attackerID)
        if not isinstance(hp, (int, float)):
            return False
        maxhp = attacker['vehicleType'].maxHealth
        return maxhp > 0 and hp < maxhp * _PERK_DESPERADO_HP_THRESHOLD
    except Exception:
        return False


def _enemy_melee_active(attackerID):
    """敌方启发式：50m 内有我方车辆时视为短兵相接已触发。"""
    try:
        atk_pos = _getVehiclePos2D(attackerID)
        if atk_pos is None:
            return False
        BWP = BigWorld.player()
        my_team = BWP.team
        for vid, vdata in BWP.arena.vehicles.items():
            if vid == attackerID:
                continue
            try:
                if vdata.get('team') != my_team:
                    continue
            except Exception:
                continue
            ally_pos = _getVehiclePos2D(vid)
            if ally_pos is None:
                continue
            dx = atk_pos[0] - ally_pos[0]
            dz = atk_pos[1] - ally_pos[1]
            if dx * dx + dz * dz <= _PERK_MELEE_RANGE_M * _PERK_MELEE_RANGE_M:
                return True
    except Exception:
        pass
    return False


def _calc_perk_reload_factor(attackerID, attacker):
    """计算特长对装填的加法合成因子。
    返回 (factor_sum, brotherhood_active, info, source)：
      factor_sum   — Σ加成，调用方做 reload *= (1 + factor_sum)
      brotherhood  — 观战队友是否触发兄弟连（用于 +5% 乘员）
      info         — 已应用特长名，供日志
      source       — 'ally'（读真实状态）/ 'enemy'（启发式）/ '-'
    规则：
      - 攻击方 == 当前观战队友（且非自己）：读该车辆 .perks 的 ACTIVE 状态
      - 攻击方为敌方/其他：启发式应用 破釜沉舟 + 短兵相接
      - 自己的车：不处理（走服务器实时装填，已含全部特长，避免重复叠加）
    """
    factor_sum = 0.0
    brotherhood = False
    applied = []
    source = u'-'
    cfg = ElkRDA_settings.get('perk_estimate') or {}
    own_id = None
    try:
        own_id = BigWorld.player().playerVehicleID
    except Exception:
        pass

    is_ally_spec = False
    if cfg.get('ally_active_perks', True) and attackerID is not None and attackerID != own_id:
        try:
            ent = _get_controlled_vehicle_entity()
        except Exception:
            ent = None
        if ent is not None and getattr(ent, 'id', None) == attackerID:
            is_ally_spec = True
            source = u'ally'
            active = _get_active_perk_skill_names(ent)
            is_clip = _is_clip_gun(attacker)
            for pname, bonus in _LOADER_PERK_RELOAD_BONUS.items():
                if pname == 'loader_magMastery' and not is_clip:
                    continue
                if pname in active:
                    factor_sum += bonus
                    applied.append(pname)
            if 'brotherhood' in active:
                brotherhood = True

    attacker_is_enemy = False
    try:
        attacker_is_enemy = attacker is not None and attacker.get('team') is not None \
            and attacker.get('team') != BigWorld.player().team
    except Exception:
        attacker_is_enemy = False

    if not is_ally_spec and cfg.get('enemy_heuristic', True) and attacker_is_enemy:
        source = u'enemy'
        if _enemy_desperado_active(attackerID, attacker):
            factor_sum += _LOADER_PERK_RELOAD_BONUS['loader_desperado']
            applied.append('loader_desperado')
        if _enemy_melee_active(attackerID):
            factor_sum += _LOADER_PERK_RELOAD_BONUS['loader_melee']
            applied.append('loader_melee')

    info = u','.join(applied) if applied else u'-'
    return factor_sum, brotherhood, info, source


def _get_current_vehicle_class():
    BWP = BigWorld.player()
    v = None
    try:
        if BWP.isVehicleAlive:
            v = BWP.getVehicleAttached()
    except Exception:
        pass
    if v is None and BWP.arena is not None:
        try:
            spectatedID = BWP.inputHandler.ctrl.curVehicleID if hasattr(BWP.inputHandler.ctrl, 'curVehicleID') else None
            if spectatedID is not None:
                spec = BWP.arena.vehicles.get(spectatedID)
                if spec is not None:
                    tags = spec['vehicleType'].type.tags
                    for cls in ('lightTank', 'mediumTank', 'heavyTank', 'AT-SPG', 'SPG'):
                        if cls in tags:
                            return cls
        except Exception:
            pass
    if v is not None:
        try:
            tags = v.typeDescriptor.type.tags
            for cls in ('lightTank', 'mediumTank', 'heavyTank', 'AT-SPG', 'SPG'):
                if cls in tags:
                    return cls
        except Exception:
            pass
    return None


def _get_category_priority(category):
    """广播优先级：按玩家在设置窗口排定的功能顺序，返回序号（越小越先）。
    未列入顺序的功能（含特殊事件广播）返回 99，按到达先后发送。
    列表为空 = 不分优先级，全部同级先进先出。"""
    try:
        vcls = _get_current_vehicle_class()
        if vcls is None:
            return 99
        cfg = ElkRDA_settings.get('broadcast_priority') or {}
        order = cfg.get(vcls)
        if not isinstance(order, (list, tuple)):
            return 99
        try:
            return list(order).index(category)
        except ValueError:
            return 99
    except Exception:
        return 99


def _install_chat_send_hook(arenaChat):
    """包装聊天广播接口，记录本模组与其他插件最后一次发言的时间。"""
    try:
        orig = getattr(arenaChat, 'broadcast', None)
        if orig is None or getattr(orig, '_elk_chat_hook', False):
            return

        def wrapper(*args, **kwargs):
            _last_chat_sent[0] = time.time()
            return orig(*args, **kwargs)

        wrapper._elk_chat_hook = True
        arenaChat.broadcast = wrapper
        log('TAUNT', u'chat broadcast hook installed')
    except Exception:
        log_exc('CHAT-HOOK')


def _ensure_chat_hook():
    """尽早安装聊天发言钩子，让其他插件的发言也能计入 5 秒冷却。"""
    try:
        @proto_getter(PROTO_TYPE.BW_CHAT2)
        def proto(self):
            return None

        _install_chat_send_hook(proto.arenaChat)
    except Exception:
        pass


def _send_now(msg):
    try:

        @proto_getter(PROTO_TYPE.BW_CHAT2)
        def proto(self):
            return None

        arenaChat = proto.arenaChat
        _install_chat_send_hook(arenaChat)
        arenaChat.broadcast(msg.encode('utf-8', 'xmlcharrefreplace'), 0)
        _last_chat_sent[0] = time.time()
    except Exception:
        log_exc('BROADCAST')


def reset_broadcast_queue():
    """换场时清空广播队列并取消待发送回调，避免在车库/下一场误发。"""
    cb = _broadcast_timer[0]
    _broadcast_timer[0] = None
    if cb is not None:
        try:
            BigWorld.cancelCallback(cb)
        except Exception:
            pass
    _broadcast_queue[:] = []


def _filter_expired_broadcasts(now):
    filtered = []
    for p, t, msg in _broadcast_queue:
        if now - t >= _BROADCAST_EXPIRE_SECONDS:
            continue
        filtered.append((p, t, msg))
    if len(filtered) != len(_broadcast_queue):
        log('DIAG-Q', u'expired=%d threshold=%.1fs remaining=%d'
            % (len(_broadcast_queue) - len(filtered), _BROADCAST_EXPIRE_SECONDS, len(filtered)))
    _broadcast_queue[:] = filtered


def _broadcast_tick():
    _broadcast_timer[0] = None
    if not _broadcast_queue:
        return
    now = time.time()
    wait = _CHAT_SEND_INTERVAL - (now - _last_chat_sent[0])
    if wait > _CHAT_SEND_BUFFER:
        # 聊天冷却中：先剔除已过期消息，再等冷却结束后重试，不能直接丢弃排队消息
        _filter_expired_broadcasts(now)
        if not _broadcast_queue:
            return
        _broadcast_timer[0] = BigWorld.callback(wait + _CHAT_SEND_BUFFER, _broadcast_tick)
        return
    _filter_expired_broadcasts(now)
    if not _broadcast_queue:
        return
    _broadcast_queue.sort(key=lambda x: (x[0], x[1]))
    p, t, msg = _broadcast_queue.pop(0)
    log('DIAG-Q', u'send prio=%d age=%.2f remaining=%d msg=%s'
        % (p, now - t, len(_broadcast_queue), (msg or u'')[:40]))
    _send_now(msg)
    if _broadcast_queue:
        # 下一发必须等满聊天冷却，避免落入 5 秒发言限制被游戏丢弃
        _broadcast_timer[0] = BigWorld.callback(
            _CHAT_SEND_INTERVAL + _CHAT_SEND_BUFFER, _broadcast_tick)


# ── 群体嘲讽 ──────────────────────────────────────────────
# 累计己方各车对敌方造成的伤害，用于判断自己的伤害是否超过所设定的阈值。
teamDamageCache = {}
tauntFiredBatches = set()
_taunt_arena_id = [None]
_client_stats_ok = [False]
TAUNT_TOTAL_FORMAT = u'%s 伤害总值 %d'
TAUNT_TOTAL_ONLY_FORMAT = u'队友伤害总值 %d'


def get_client_damage(vehicleID):
    """读取客户端统计的该车伤害（服务器下发，含起火/撞击等全部来源）。
    该接口不可用或字段缺失时返回 None，由调用方回退到事件累计值。"""
    if vehicleID is None:
        return None
    try:
        BWP = BigWorld.player()
        if BWP is None or BWP.arena is None:
            return None
        stats = getattr(BWP.arena, 'statistics', None)
        if not stats:
            return None
        try:
            item = stats.get(vehicleID)
        except Exception:
            item = None
        if item is None:
            return None
        if isinstance(item, dict):
            dealt = item.get('damageDealt')
            extra = item.get('equipmentDamage')
        else:
            dealt = getattr(item, 'damageDealt', None)
            extra = getattr(item, 'equipmentDamage', 0)
        if dealt is None:
            return None
        try:
            value = int(dealt) + int(extra or 0)
        except (TypeError, ValueError):
            return None
        if not _client_stats_ok[0]:
            _client_stats_ok[0] = True
            log('TAUNT', u'client statistics available, sample=%d' % value)
        return value
    except Exception:
        return None


def record_team_damage(attackerID, attackerTeam, defenderTeam, damage):
    """累计己方对敌伤害，并在自己达到嘲讽阈值时触发广播。"""
    try:
        _ensure_chat_hook()
        BWP = BigWorld.player()
        if BWP is None or not damage or damage <= 0:
            return
        if attackerTeam is None or attackerTeam != BWP.team:
            return
        if defenderTeam is None or defenderTeam == BWP.team:
            return
        arenaID = None
        try:
            arenaID = BWP.arena.uniqueID
        except Exception:
            arenaID = None
        if arenaID is None:
            arenaID = id(BWP.arena)
        if arenaID != _taunt_arena_id[0]:
            _taunt_arena_id[0] = arenaID
            teamDamageCache.clear()
            tauntFiredBatches.clear()
        teamDamageCache[attackerID] = teamDamageCache.get(attackerID, 0) + damage
        _check_group_taunt(BWP.playerVehicleID)
    except Exception:
        log_exc('TAUNT-RECORD')


def _taunt_pick_target():
    """返回队友中伤害最高者的 (vehicleID, 伤害, 名字)。"""
    bestID = None
    bestDamage = 0
    try:
        BWP = BigWorld.player()
        playerID = BWP.playerVehicleID
        allyIDs = [vid for vid, vdata in BWP.arena.vehicles.iteritems()
                   if vid != playerID and vdata.get('team') == BWP.team]
    except Exception:
        playerID = None
        allyIDs = list(teamDamageCache.keys())
    for vid in allyIDs:
        if vid == playerID:
            continue
        val = get_client_damage(vid)
        if val is None:
            val = teamDamageCache.get(vid, 0)
        if val > bestDamage:
            bestDamage = val
            bestID = vid
    bestName = u''
    if bestID is not None:
        try:
            vdata = BigWorld.player().arena.vehicles.get(bestID)
            if vdata is not None:
                bestName = vdata.get('name') or u''
        except Exception:
            bestName = u''
    return bestID, bestDamage, bestName


def _dispatch_taunt(batch, attempts):
    """发送群体嘲讽。处于 5 秒发言冷却内则延迟重试，重试时按最新伤害重算文本。"""
    try:
        if attempts > 12:
            log('TAUNT', u'dropped after repeated chat cooldown')
            return
        wait = _CHAT_SEND_INTERVAL - (time.time() - _last_chat_sent[0])
        if wait > 0.05:
            BigWorld.callback(wait + 0.05, lambda: _dispatch_taunt(batch, attempts + 1))
            return
        threshold = _to_int(batch.get('threshold', 0), 0) or 0
        text = batch.get('text')
        text = text.strip() if isinstance(text, basestring) else u''
        bestID, bestDamage, bestName = _taunt_pick_target()
        msg = None
        if bestDamage > threshold:
            if bestName:
                msg = TAUNT_TOTAL_FORMAT % (bestName, bestDamage)
            else:
                msg = TAUNT_TOTAL_ONLY_FORMAT % bestDamage
        elif text:
            msg = text
        if msg:
            _send_now(msg)
            log('TAUNT', u'broadcast (attempt=%d): %s' % (attempts, msg))
    except Exception:
        log_exc('TAUNT-SEND')


def _check_group_taunt(playerID):
    try:
        cfg = ElkRDA_settings.get('taunt_group') or {}
        if not cfg.get('enabled', False):
            return
        own = get_client_damage(playerID)
        if own is None:
            own = teamDamageCache.get(playerID, 0)
        if own <= 0:
            return
        batches = cfg.get('batches') or []
        for i, batch in enumerate(batches[:4]):
            if i in tauntFiredBatches or not isinstance(batch, dict):
                continue
            threshold = _to_int(batch.get('threshold', 0), 0) or 0
            if threshold <= 0 or own < threshold:
                continue
            tauntFiredBatches.add(i)
            _dispatch_taunt(batch, 0)
    except Exception:
        log_exc('TAUNT-CHECK')


def _do_broadcast(msg, category='outgoing'):
    if msg is None or msg == u'':
        return
    priority = _get_category_priority(category)
    if len(_broadcast_queue) >= _BROADCAST_QUEUE_MAX:
        # 丢弃优先级最低（序号最大）中最晚入队的一条
        _broadcast_queue.sort(key=lambda x: (-x[0], -x[1]))
        dropped = _broadcast_queue.pop(0)
        _BROADCAST_LOG_COUNT[0] += 1
        if _BROADCAST_LOG_COUNT[0] % 20 == 1:
            log('QUEUE', u'queue full, dropped priority=%d msg=%s'
                % (dropped[0], (dropped[2] or u'')[:40]))
    _broadcast_queue.append((priority, time.time(), msg))
    log('DIAG-Q', u'enqueue cat=%s prio=%d len=%d timer=%s'
        % (category, priority, len(_broadcast_queue), _broadcast_timer[0] is not None))
    if _broadcast_timer[0] is None:
        _broadcast_timer[0] = BigWorld.callback(0.0, _broadcast_tick)
