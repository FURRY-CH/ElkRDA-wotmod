# -*- coding: utf-8 -*-
"""把 ElkRDA 设置接入游戏右下角的 Mod Menu（aslainMenu / modsSettingsApi）。

优先使用 aslain 的 gui.aslainMenu，其次回退到原版 gui.modsSettingsApi；
两者模板格式一致：{'modDisplayName', 'column1', 'column2'}。

所有界面文案通过 language.tr() 读取，支持 zh-cn / zh-tw / en 三语言。
"""
from gui.mods.elk_rda import core
from gui.mods.elk_rda import language

MOD_LINKAGE = 'ElkRDA'

_api = None
_api_source = ''
_installed = [False]
# 语言切换后重新注册模板的防抖标记
_reregister_pending = [False]


# 各车型可参与优先级排序的广播功能键（特殊事件广播不参与）
_PRIORITY_FUNCS_BASE = ['incoming', 'low_health', 'announce_spg']
_PRIORITY_FUNCS_GUN = _PRIORITY_FUNCS_BASE + ['outgoing', 'big_gun', 'black_gun']
_PRIORITY_FUNCS_SPG = _PRIORITY_FUNCS_BASE + ['spg_damage']

# 功能键 -> language STRINGS key
_FUNC_LABEL_KEY = {
    'incoming': 'priority_incoming',
    'low_health': 'priority_low_health',
    'announce_spg': 'priority_announce_spg',
    'outgoing': 'priority_outgoing',
    'big_gun': 'priority_big_gun',
    'black_gun': 'priority_black_gun',
    'spg_damage': 'priority_spg_damage',
}

# (配置键车型名, 车名 tr key, 可用功能列表, 窗口字段名前缀)
_PRIORITY_CLASSES = [
    ('lightTank', 'class_light', _PRIORITY_FUNCS_GUN, 'priorityLightTank'),
    ('mediumTank', 'class_medium', _PRIORITY_FUNCS_GUN, 'priorityMediumTank'),
    ('heavyTank', 'class_heavy', _PRIORITY_FUNCS_GUN, 'priorityHeavyTank'),
    ('AT-SPG', 'class_td', _PRIORITY_FUNCS_GUN, 'priorityTD'),
    ('SPG', 'class_spg', _PRIORITY_FUNCS_SPG, 'prioritySPG'),
]

_NUMBER_CONFIG = {
    'incomingBroadcastMinDamage': (0, 5000, 50),
    'outgoingBroadcastMinDamage': (0, 5000, 50),
    'lowHealthThreshold': (30, 80, 5),
    'lowHealthCriticalThreshold': (10, 30, 5),
    'burstCompressionWindowSeconds': (1, 10, 1),
    'blackGunMinDistance': (300, 550, 10),
}


def _resolve_api():
    global _api, _api_source
    if _api is not None:
        return _api
    try:
        from gui.aslainMenu import g_modsSettingsApi
        _api = g_modsSettingsApi
        _api_source = 'aslainMenu'
        return _api
    except Exception:
        pass
    try:
        from gui.modsSettingsApi import g_modsSettingsApi
        _api = g_modsSettingsApi
        _api_source = 'modsSettingsApi'
        return _api
    except Exception:
        pass
    return None


def _cfg(flat, default=None):
    node = core.ElkRDA_settings or {}
    for part in flat.split('.'):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def _is_on(flat, default=True):
    return bool(_cfg(flat, default))


def _checkbox(text, var_name, value):
    return {'type': 'CheckBox',
            'text': text,
            'varName': var_name,
            'value': bool(value)}


def _stepper(text, var_name, value, cfg):
    minimum, maximum, interval = cfg
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = minimum
    if value < minimum:
        value = minimum
    if value > maximum:
        value = maximum
    return {'type': 'NumericStepper',
            'text': text,
            'varName': var_name,
            'value': value,
            'minimum': minimum,
            'maximum': maximum,
            'snapInterval': interval,
            'canManualInput': True}


def _float_stepper(text, var_name, value, cfg):
    """浮点步进器（保留 1 位小数），用于乘员技能百分比。"""
    minimum, maximum, interval = cfg
    value = core._to_float(value)
    if value is None:
        value = minimum
    if value < minimum:
        value = minimum
    if value > maximum:
        value = maximum
    return {'type': 'NumericStepper',
            'text': text,
            'varName': var_name,
            'value': value,
            'minimum': minimum,
            'maximum': maximum,
            'snapInterval': interval,
            'canManualInput': True}


def _label(text):
    return {'type': 'Label',
            'text': text}


def _text_input(text, var_name, value):
    if not isinstance(value, basestring):
        value = u''
    return {'type': 'TextInput',
            'text': text,
            'varName': var_name,
            'value': value}


def _taunt_blocks():
    raw = _cfg('taunt_group.batches', [])
    if not isinstance(raw, (list, tuple)):
        raw = []
    out = []
    for i in range(4):
        out.append(raw[i] if i < len(raw) and isinstance(raw[i], dict) else {})
    items = [_label(language.tr('section_taunt')),
             _checkbox(language.tr('opt_taunt_enabled'), 'tauntEnabled', _is_on('taunt_group.enabled', False))]
    for i in range(4):
        batch = out[i]
        items.append(_stepper(language.tr('taunt_batch_threshold', i + 1),
                              'tauntBatch%dThreshold' % (i + 1),
                              batch.get('threshold', 0),
                              (0, 30000, 100)))
        items.append(_text_input(language.tr('taunt_batch_text', i + 1),
                                 'tauntBatch%dText' % (i + 1),
                                 batch.get('text', u'')))
    return items


def _dropdown(text, var_name, value, labels):
    try:
        value = int(value)
    except (TypeError, ValueError):
        value = 0
    if value < 0 or value >= len(labels):
        value = 0
    return {'type': 'Dropdown',
            'text': text,
            'varName': var_name,
            'value': value,
            'options': [{'label': l} for l in labels]}


def _priority_blocks():
    items = [_label(language.tr('section_priority'))]
    for idx, (cls_key, label_key, funcs, prefix) in enumerate(_PRIORITY_CLASSES):
        current = _cfg('broadcast_priority.' + cls_key, [])
        if not isinstance(current, (list, tuple)):
            current = []
        labels = [language.tr('priority_none')] + [language.tr(_FUNC_LABEL_KEY[f]) for f in funcs]
        if idx:
            items.append(_empty(4))
        items.append(_label(language.tr(label_key)))
        for i in range(len(funcs)):
            cat = current[i] if i < len(current) else ''
            try:
                fidx = funcs.index(cat) + 1
            except ValueError:
                fidx = 0
            items.append(_dropdown(language.tr('priority_nth', i + 1),
                                   '%s%d' % (prefix, i + 1), fidx, labels))
    return items


def _empty(height=6):
    return {'type': 'Empty',
            'height': height}


def _language_block():
    labels = [name for _, name in language.LANGUAGES]
    return [
        _label(language.tr('section_language')),
        _dropdown(language.tr('opt_language'), 'language',
                  language.lang_index(), labels),
    ]


# 通风 / 输弹档位（下拉框索引 -> 百分比），同一类只能选一个，天然互斥
_RELOAD_VENT_VALUES = (0.0, 5.0, 6.0, 7.5, 8.5)
_RELOAD_VENT_KEYS = ('reload_none', 'reload_vent_white5', 'reload_vent_white6',
                     'reload_vent_red', 'reload_vent_purple')
_RELOAD_RAMMER_VALUES = (0.0, 10.0, 11.5, 12.5, 13.5)
_RELOAD_RAMMER_KEYS = ('reload_none', 'reload_rammer_white10', 'reload_rammer_white115',
                       'reload_rammer_red', 'reload_rammer_purple')


def _nearest_index(value, values):
    """按数值找下拉框索引（配置里可能是旧版布尔值，统一用 core 的转换）。"""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 0
    best, best_diff = 0, None
    for i, v in enumerate(values):
        diff = abs(v - value)
        if best_diff is None or diff < best_diff:
            best, best_diff = i, diff
    return best


def _reload_block():
    """装填估算：乘员技能百分比 + 通风/输弹档位 + 大补给。"""
    return [
        _label(language.tr('section_reload')),
        _float_stepper(language.tr('opt_reload_skill'), 'reloadSkill',
                       core._reload_setting_num('skill', 100.0), (0, 150, 0.1)),
        _dropdown(language.tr('opt_reload_vent'), 'reloadVent',
                  _nearest_index(core._reload_setting_num('ventilation', 5.0), _RELOAD_VENT_VALUES),
                  [language.tr(k) for k in _RELOAD_VENT_KEYS]),
        _dropdown(language.tr('opt_reload_rammer'), 'reloadRammer',
                  _nearest_index(core._reload_setting_num('rammer', 10.0), _RELOAD_RAMMER_VALUES),
                  [language.tr(k) for k in _RELOAD_RAMMER_KEYS]),
        _checkbox(language.tr('opt_reload_ration'), 'reloadRation', _is_on('reload.ration', False)),
    ]


def _measured_reload_block():
    """实测装填（数秒）：风险告知 + 责任确认（勾选即开启功能）。"""
    return [
        _empty(),
        _label(language.tr('section_measured_reload')),
        _label(language.tr('measured_reload_warn1')),
        _label(language.tr('measured_reload_warn2')),
        _checkbox(language.tr('opt_measured_reload_consent'), 'measuredReloadConsent',
                  _is_on('measured_reload.consent', False)),
    ]


def _build_template():
    column1 = [
        _label(language.tr('section_global')),
        _checkbox(language.tr('opt_spectator'), 'spectator', _is_on('spectator', True)),
        _checkbox(language.tr('opt_only_spotted'), 'onlySpotted', _is_on('only_spotted', False)),
        _checkbox(language.tr('opt_real_damage_roll'), 'realDamageRoll', _is_on('real_damage_roll', False)),
        _empty(),
    ] + _language_block() + [
        _empty(),
        _label(language.tr('section_local_hints')),
        _checkbox(language.tr('opt_incoming_enabled'), 'incomingEnabled', _is_on('incoming.enabled', True)),
        _checkbox(language.tr('opt_incoming_nodamage'), 'incomingNodamageEnabled', _is_on('incoming_nodamage.enabled', True)),
        _checkbox(language.tr('opt_outgoing_enabled'), 'outgoingEnabled', _is_on('outgoing.enabled', True)),
        _checkbox(language.tr('opt_outgoing_nodamage'), 'outgoingNodamageEnabled', _is_on('outgoing_nodamage.enabled', True)),
        _checkbox(language.tr('opt_burst_compression'), 'burstCompressionEnabled', _is_on('burst_compression.enabled', True)),
        _stepper(language.tr('opt_burst_window'), 'burstCompressionWindowSeconds',
                 _cfg('burst_compression.window_seconds', 3),
                 _NUMBER_CONFIG['burstCompressionWindowSeconds']),
        _checkbox(language.tr('opt_announce_spg'), 'announceSpgEnabled', _is_on('announce_spg.enabled', True)),
    ] + _measured_reload_block()

    column2 = [
        _label(language.tr('section_team_broadcast')),
        _checkbox(language.tr('opt_incoming_broadcast'), 'incomingBroadcastEnabled', _is_on('announce_incoming_damage.enabled', True)),
        _stepper(language.tr('opt_incoming_broadcast_min'), 'incomingBroadcastMinDamage',
                 _cfg('announce_incoming_damage.min_damage', 700),
                 _NUMBER_CONFIG['incomingBroadcastMinDamage']),
        _checkbox(language.tr('opt_outgoing_broadcast'), 'outgoingBroadcastEnabled', _is_on('announce_outgoing_damage.enabled', True)),
        _stepper(language.tr('opt_outgoing_broadcast_min'), 'outgoingBroadcastMinDamage',
                 _cfg('announce_outgoing_damage.min_damage', 800),
                 _NUMBER_CONFIG['outgoingBroadcastMinDamage']),
        _checkbox(language.tr('opt_spg_broadcast'), 'spgBroadcastEnabled', _is_on('announce_outgoing_damage.spg_broadcast_enabled', True)),
        _checkbox(language.tr('opt_big_gun_broadcast'), 'bigGunBroadcastEnabled', _is_on('announce_outgoing_damage.big_gun_broadcast_enabled', True)),
        _checkbox(language.tr('opt_low_health_broadcast'), 'lowHealthBroadcastEnabled', _is_on('announce_low_health.enabled', True)),
        _stepper(language.tr('opt_low_health_threshold'), 'lowHealthThreshold',
                 _cfg('announce_low_health.threshold', 50),
                 _NUMBER_CONFIG['lowHealthThreshold']),
        _stepper(language.tr('opt_low_health_critical'), 'lowHealthCriticalThreshold',
                 _cfg('announce_low_health.critical_threshold', 20),
                 _NUMBER_CONFIG['lowHealthCriticalThreshold']),
        _empty(),
        _label(language.tr('section_special')),
        _checkbox(language.tr('opt_ammo_rack'), 'ammoRackBroadcastEnabled', _is_on('announce_ammo_rack.enabled', True)),
        _checkbox(language.tr('opt_fire'), 'fireDamageBroadcastEnabled', _is_on('announce_fire_damage.enabled', True)),
        _checkbox(language.tr('opt_ramming'), 'rammingBroadcastEnabled', _is_on('announce_ramming.enabled', True)),
        _checkbox(language.tr('opt_fall'), 'fallBroadcastEnabled', _is_on('announce_fall.enabled', True)),
    ]

    # 优先级放在左列（左列原本较短），群体嘲讽等放在右列，两列高度尽量接近
    column1 = column1 + [_empty()] + _priority_blocks()

    column2 = column2 + [_empty()] + _taunt_blocks() + [_empty()] + _reload_block() + [
        _empty(),
        _label(language.tr('section_black_gun')),
        _stepper(language.tr('black_gun_min_dist'), 'blackGunMinDistance',
                 _cfg('announce_black_gun.min_distance', 350),
                 _NUMBER_CONFIG['blackGunMinDistance']),
        _empty(),
        _label(language.tr('section_log')),
        _checkbox(language.tr('opt_logging'), 'loggingEnabled', _is_on('logging.enabled', True)),
        _checkbox(language.tr('opt_logging_rotate'), 'loggingRotateEnabled', _is_on('logging.rotate_enabled', True)),
    ]

    return {'modDisplayName': language.tr('mod_display_name'),
            'column1': column1,
            'column2': column2}


def _reregister_template():
    """按当前语言重建并重新注册设置模板（语言切换后调用，无需重启游戏）。

    设置界面的标签文本是在注册模板时一次性生成的，切换语言后必须重新注册，
    新模板才会写入设置 API 的模板表；随后重新打开设置窗口即按新语言显示。
    """
    api = _resolve_api()
    if api is None:
        return False
    try:
        # 先移除此前注册的同一回调，避免重复注册（Event 支持 -= 时生效）
        try:
            ev = getattr(api, 'onSettingsChanged', None)
            if ev is not None:
                ev -= _on_settings_changed
        except Exception:
            pass
        api.setModTemplate(MOD_LINKAGE, _build_template(), _on_settings_changed)
        core.log('MODUI', u'template re-registered, language=%s' % language.get_language())
        return True
    except Exception:
        core.log_exc('MODUI-REREGISTER')
        return False


def _schedule_reregister():
    """延迟到配置写入完成后再重建模板（回调执行期间不宜直接改注册表）。"""
    if _reregister_pending[0]:
        return
    _reregister_pending[0] = True

    def _run():
        _reregister_pending[0] = False
        _reregister_template()

    try:
        import BigWorld
        BigWorld.callback(0.1, _run)
    except Exception:
        _run()


def _on_settings_changed(linkage, new_settings):
    if linkage != MOD_LINKAGE or not isinstance(new_settings, dict):
        return
    patch = {}

    # 语言下拉框：索引 -> 语言代码（特殊处理，不走通用 bool/int 转换）
    if 'language' in new_settings:
        patch['language'] = language.language_by_index(new_settings.get('language'))
        # 语言变了：按新语言重建设置界面模板
        _schedule_reregister()

    # 实测装填（数秒）：责任确认即功能开关，勾选开启、取消关闭
    if 'measuredReloadConsent' in new_settings:
        consent = bool(new_settings.get('measuredReloadConsent',
                                        _is_on('measured_reload.consent', False)))
        if consent != _is_on('measured_reload.consent', False):
            core.log('UNLOCK', u'responsibility notice consent=%s' % consent)
        patch['measured_reload.consent'] = consent
        patch['measured_reload.enabled'] = consent

    for js_key, flat_key in core._FIELD_MAP.iteritems():
        if js_key not in new_settings:
            continue
        value = new_settings[js_key]
        if js_key in core._FLOAT_KEYS:
            value = core._to_float(value)
            if value is None:
                continue
        elif js_key in core._NUMERIC_KEYS:
            value = core._to_int(value)
            if value is None:
                continue
        else:
            value = bool(value)
        patch[flat_key] = value

    # 通风 / 输弹档位下拉框：索引 -> 百分比（单选框，互斥）
    if 'reloadVent' in new_settings:
        try:
            idx = int(new_settings.get('reloadVent'))
        except (TypeError, ValueError):
            idx = 0
        if 0 <= idx < len(_RELOAD_VENT_VALUES):
            patch['reload.ventilation'] = _RELOAD_VENT_VALUES[idx]
    if 'reloadRammer' in new_settings:
        try:
            idx = int(new_settings.get('reloadRammer'))
        except (TypeError, ValueError):
            idx = 0
        if 0 <= idx < len(_RELOAD_RAMMER_VALUES):
            patch['reload.rammer'] = _RELOAD_RAMMER_VALUES[idx]

    for cls_key, _, funcs, prefix in _PRIORITY_CLASSES:
        order = []
        touched = False
        for i in range(1, len(funcs) + 1):
            key = '%s%d' % (prefix, i)
            if key not in new_settings:
                continue
            touched = True
            try:
                idx = int(new_settings[key])
            except (TypeError, ValueError):
                continue
            if 1 <= idx <= len(funcs):
                cat = funcs[idx - 1]
                if cat not in order:
                    order.append(cat)
        if touched:
            patch['broadcast_priority.' + cls_key] = order

    taunt_enabled = bool(new_settings.get('tauntEnabled', _is_on('taunt_group.enabled', False)))
    taunt_touched = False
    batches = []
    seen = set()
    for i in range(4):
        tkey = 'tauntBatch%dThreshold' % (i + 1)
        xkey = 'tauntBatch%dText' % (i + 1)
        if tkey in new_settings or xkey in new_settings:
            taunt_touched = True
        threshold = core._to_int(new_settings.get(tkey, 0)) or 0
        if threshold < 0:
            threshold = 0
        if threshold > 30000:
            threshold = 30000
        if threshold > 0:
            if threshold in seen:
                threshold = 0
            else:
                seen.add(threshold)
        text = new_settings.get(xkey, u'')
        if not isinstance(text, basestring):
            text = u''
        batches.append({'threshold': threshold, 'text': text.strip()})
    if 'tauntEnabled' in new_settings or taunt_touched:
        patch['taunt_group.enabled'] = taunt_enabled
        if taunt_touched:
            patch['taunt_group.batches'] = batches

    if not patch:
        core.log('MODUI', u'onSettingsChanged: empty patch')
        return
    try:
        ok = core.apply_patch(patch)
        if 'logging.enabled' in patch:
            core.log_set_enabled(patch['logging.enabled'])
        if 'logging.rotate_enabled' in patch:
            core.log_set_rotate_enabled(patch['logging.rotate_enabled'])
        core.log('MODUI', u'applied %d field(s) via %s: %s (save=%s)' % (
            len(patch), _api_source, ','.join(sorted(patch.keys())), ok))
    except Exception:
        core.log_exc('MODUI-APPLY')


def _register():
    if _installed[0]:
        return True
    api = _resolve_api()
    if api is None:
        core.log('MODUI', u'no settings api found (gui.aslainMenu / gui.modsSettingsApi), skip')
        return False
    try:
        api.setModTemplate(MOD_LINKAGE, _build_template(), _on_settings_changed)
        _installed[0] = True
        core.log('MODUI', u'registered template via %s' % _api_source)
        return True
    except Exception:
        core.log_exc('MODUI-REGISTER')
        return False


def install():
    if _installed[0]:
        return True
    try:
        return _register()
    except Exception:
        core.log_exc('MODUI-INSTALL')
        return False
