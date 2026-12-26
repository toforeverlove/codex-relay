"""Normalize execution preferences only. Never scan implementation text for options."""
import json
import re
import subprocess as sp
import unicodedata

LEVELS = {
    "minimal": ("极简", "最小"), "low": ("低", "低档", "低强度", "轻量"),
    "medium": ("中", "中等", "中档", "中等强度"), "high": ("高", "高档", "高强度"),
    "xhigh": ("超高", "超高强度", "extra high", "x-high"),
    "max": ("最大", "最大强度"), "ultra": ("极致", "极高", "极致强度"),
    "none": ("无", "关闭推理"), "persistent": ("持久", "持续"),
}
SWITCH = {
    "on": ("开", "打开", "开启", "启用", "开通", "用", "使用", "开着", "打开了", "true", "enable", "enabled"),
    "off": ("关", "关闭", "禁用", "不开启", "不要开启", "不要开", "不要打开", "别开", "不用",
            "不要用", "不使用", "不开", "不要", "不启用", "别用", "关掉", "停用", "取消", "false", "disable", "disabled"),
}
SLUG = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}')


def normalize(value):
    return unicodedata.normalize('NFKC', value).casefold().strip()


def key(value):
    return re.sub(r'[\s_-]+', '', normalize(value))


def catalog(command):
    result = sp.run(command + ['debug', 'models'], stdin=sp.DEVNULL, capture_output=True,
                    encoding='utf-8', errors='replace', timeout=40)
    if result.returncode:
        raise RuntimeError('无法获取 Codex 模型目录，请检查登录、网络和 CLI 版本。')
    try:
        entries = json.loads(result.stdout)['models']
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError('无法识别 Codex 模型目录，请检查 CLI 版本。') from exc
    rows = {}
    for m in entries:
        slug = m.get('slug', '')
        if m.get('visibility', 'list') != 'list' or not SLUG.fullmatch(slug):
            continue
        speeds = m.get('additional_speed_tiers') or []
        fast = 'fast' in speeds or any(t.get('id') in ('fast', 'priority')
                                       for t in m.get('service_tiers') or [])
        rows[slug] = dict(name=m.get('display_name') or slug, fast=fast,
                          efforts=[e['effort'] for e in m.get('supported_reasoning_levels') or []])
    if not rows:
        raise RuntimeError('Codex 未列出可选模型，请检查登录状态。')
    return rows


def available(rows):
    return '\n'.join(f"{model}  ·  {', '.join(info['efforts']) or '未声明推理档位'}  ·  "
                      f"Fast {'支持' if info['fast'] else '未列出'}" for model, info in rows.items())


def model_id(value, rows):
    token = key(value)
    if not token or not re.fullmatch(r'[a-z0-9.]+', token) or token == 'gpt':
        raise ValueError('请指定模型。')
    names = [slug for slug, info in rows.items() if token in (key(slug), key(info['name']))]
    if not names:
        # Accept a version or a unique family, never a made-up partial slug.
        for slug in rows:
            pieces = slug.split('-')
            aliases = {key(slug).removeprefix('gpt'), key(pieces[-1])}
            if len(pieces) >= 3 and re.fullmatch(r'\d+(?:\.\d+)?', pieces[1]):
                aliases.update((pieces[1], key('-'.join(pieces[:2]))))
            if token in aliases:
                names.append(slug)
    if len(names) != 1:
        raise ValueError('模型不存在或名称不唯一，请从 models 中选择完整名称。候选 ' +
                         '、'.join(names or rows))
    return names[0]


def option(value, choices, name):
    if not isinstance(value, str):
        raise ValueError(f'{name}格式错误。')
    for code, aliases in choices.items():
        if normalize(value) in (code, *aliases):
            return code
    raise ValueError(f'{name}无法识别，可选 ' + '、'.join(choices))


def parse_preferences(text):
    """Parse just the user's short preference clause, rejecting ambiguous residue."""
    prefs = {}
    def put(field, value):
        if field in prefs and prefs[field] != value:
            raise ValueError('同一项出现相互冲突的设置，请只保留一种选择。')
        prefs[field] = value
        return ' '

    def words(values):
        return '|'.join(map(re.escape, sorted(values, key=len, reverse=True)))

    def speed(m):
        word = m.group('before') or m.group('after')
        return put('fast', option(word, SWITCH, 'Fast') if word else 'on')

    def strength(m):
        return put('effort', option(m.group(1), LEVELS, '推理强度'))

    text = normalize(text)
    if not text or len(text) > 220:
        raise ValueError('请仅传递简短的模型、推理强度和 Fast 偏好。')
    switches = words([v for k, values in SWITCH.items() for v in (k, *values)])
    levels = words([v for k, values in LEVELS.items() for v in (k, *values)])
    speed_name = r'(?:fast(?:\s*模式)?|快速模式|加速模式)'
    text = re.sub(r'(?<![a-z0-9])(?:(?P<before>' + switches + r')\s*' + speed_name +
                  r'|' + speed_name + r'(?:\s*(?:设为|设置为|[:=])?\s*(?P<after>' +
                  switches + r'))?)(?![a-z0-9])', speed, text)
    text = re.sub(r'(?<![a-z0-9])(' + levels + r')(?![a-z0-9])', strength, text)
    text = re.sub(r'推理强度|思考强度|推理|思考|强度|模型|指定|设为|设置为|换成|切换到|改成|改为|改用|换用|只|本次|这次|请|使用|选用|采用|用|将|为|选择|以及|并且|并|和|档位|档|\b(?:codex|model|effort|reasoning|use|with|and)\b', ' ', text)
    text = re.sub(r'[,、;:。=+]+', ' ', text).strip()
    if text:
        if not re.fullmatch(r'[a-z0-9][a-z0-9._ -]*', text):
            raise ValueError('偏好含不明确的词语，请分开指定模型、推理强度和 Fast 开关。')
        put('model', text)
    if not prefs:
        raise ValueError('请说明要调整的模型、推理强度或 Fast。')
    return prefs


def resolve(command, previous, options, preference=None, current_model=None):
    """Resolve explicit settings over prior settings, never modifying global config."""
    chosen = {k: previous[k] for k in ('model', 'effort', 'fast') if k in previous}
    supplied = {k: v for k, v in options.items() if v is not None}
    if preference is not None:
        if supplied:
            raise ValueError('请使用自然语言偏好或独立的选择参数，不要同时传递。')
        supplied = parse_preferences(preference)
    chosen.update(supplied)
    if 'effort' in chosen:
        chosen['effort'] = option(chosen['effort'], LEVELS, '推理强度')
    if 'fast' in chosen:
        chosen['fast'] = option(chosen['fast'], SWITCH, 'Fast')
    if 'model' in chosen or 'effort' in chosen or chosen.get('fast') == 'on':
        rows = catalog(command)
        if 'model' in chosen:
            if not isinstance(chosen['model'], str):
                raise ValueError('模型名称格式错误。')
            selected = chosen['model'] = model_id(chosen['model'], rows)
        else:
            selected = current_model() if current_model else None
        if not selected or selected not in rows:
            raise ValueError('无法确认当前模型的能力，请从 models 中指定完整模型名称。')
        info = rows[selected]
        if 'effort' in chosen and chosen['effort'] not in info['efforts']:
            raise ValueError(f"{selected} 不支持该推理强度，可选 " + '、'.join(info['efforts']))
        if chosen.get('fast') == 'on' and not info['fast']:
            raise ValueError(f'{selected} 的模型目录没有列出 Fast 支持，已停止。')
    return chosen


def describe(prefs, prior=False):
    fallback = '沿用会话' if prior else 'CLI 默认'
    fast = {'on':'开启（可能增加额度消耗）', 'off':'关闭'}.get(prefs.get('fast'), fallback)
    return (f"执行请求  模型 {prefs.get('model', fallback)} · "
            f"推理 {prefs.get('effort', fallback)} · Fast {fast}")


def flags(prefs):
    result = []
    for key in ('model', 'effort'):
        if key in prefs:
            result += ['--' + key, prefs[key]]
    if 'fast' in prefs:
        result += ['--service-tier', 'fast' if prefs['fast'] == 'on' else 'default']
    return result
