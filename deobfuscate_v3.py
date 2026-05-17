"""
精确反混淆 jsjiami.com.v7
算法链路: base64(custom) → URL-decode → RC4(per-key)
"""
import re, sys, json

with open(r'C:\tool\Tdx MPV V1.24++\company\开盘啦精选板块直导通达信_反混淆.html', 'r', encoding='utf-8') as f:
    html = f.read()

script = re.search(r'<script>(.*?)</script>', html, re.DOTALL).group(1)

# ====== Step 1: 提取字符串数组 ======
# 找到 _0x1c80 函数中 _0x5a077e 数组
# 数组格式: return[...  '...',  '...',  ...].concat([...]).concat([...])

# 提取 _0x5a077e 初始化和所有 concat 块
# 找 const _0x5a077e=(function(){return[...]
# 然后 .concat([...]) .concat([...]) ...
# 最后 }())

# 用更稳健的方式：提取 return 和 }() 之间的所有单引号字符串
func1c80 = re.search(r'function _0x1c80\(\)\{const _0x5a077e=.*?\n\};', script, re.DOTALL)
if not func1c80:
    print("ERROR: 找不到 _0x1c80 函数")
    sys.exit(1)

func_body = func1c80.group(0)

# 提取所有单引号字符串（处理转义）
strings_raw = []
pattern = r"'([^'\\]*(?:\\.[^'\\]*)*)'"
for m in re.finditer(pattern, func_body):
    s = m.group(1)
    # 处理转义
    s = s.replace("\\'", "'").replace("\\\\", "\\")
    strings_raw.append(s)

print(f"提取到 {len(strings_raw)} 个字符串")

# 第一个字符串是 jsjiami.com.v7 标记，从第二个开始是加密字面量
# 但 concat 调用中还有字符串... 我们全部保留

# ====== Step 2: 实现 base64 解码 (custom charset) ======
# jsjiami 自定义字符集: a-z, A-Z, 0-9, +, /, =
CUSTOM_B64 = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/='

def b64_decode(s):
    """解码自定义base64"""
    result = bytearray()
    buf = 0
    bits = 0
    for ch in s:
        idx = CUSTOM_B64.find(ch)
        if idx == -1:
            continue
        if idx == 64:  # '='
            break
        buf = (buf << 6) | idx
        bits += 6
        if bits >= 8:
            bits -= 8
            result.append((buf >> bits) & 0xFF)
            buf &= (1 << bits) - 1
    # URL decode: 每个字节 → %XX → decodeURIComponent
    url_encoded = ''
    for b in result:
        url_encoded += f'%{b:02X}'

    # Python URL decode
    from urllib.parse import unquote
    return unquote(url_encoded)

def rc4(data, key):
    """RC4 解密"""
    S = list(range(256))
    j = 0
    key_bytes = key.encode('utf-8') if isinstance(key, str) else key

    for i in range(256):
        j = (j + S[i] + key_bytes[i % len(key_bytes)]) % 256
        S[i], S[j] = S[j], S[i]

    i = j = 0
    result = []
    for byte in data.encode('latin-1') if isinstance(data, str) else data:
        i = (i + 1) % 256
        j = (j + S[i]) % 256
        S[i], S[j] = S[j], S[i]
        k = S[(S[i] + S[j]) % 256]
        result.append(ord(byte) ^ k if isinstance(byte, str) else byte ^ k)

    return bytes(result).decode('utf-8', errors='replace')


# ====== Step 3: 收集所有 (_0xXXXX(0xNN, 'KEY')) 调用 ======
BASE_OFFSET = 0x1E5

call_pattern = re.compile(r'_0x\w+\(0x([0-9a-fA-F]+)\s*,\s*\'([^\']*)\'\)')
unique_calls = {}
for m in call_pattern.finditer(script):
    idx = int(m.group(1), 16)
    key = m.group(2)
    unique_calls[(idx, key)] = unique_calls.get((idx, key), 0) + 1

print(f"找到 {len(unique_calls)} 个唯一的 (index, key) 对")

# ====== Step 4: 解码每个调用 ======
table = {}
errors = []

for (idx, key), count in sorted(unique_calls.items(), key=lambda x: x[0][0]):
    arr_idx = idx - BASE_OFFSET
    if arr_idx < 0 or arr_idx >= len(strings_raw):
        table[(idx, key)] = f"[OUT_OF_RANGE:{arr_idx}]"
        errors.append(f"0x{idx:03X}|{key}: out of range (arr_idx={arr_idx}, total={len(strings_raw)})")
        continue

    encrypted = strings_raw[arr_idx]
    try:
        step1 = b64_decode(encrypted)
        step2 = rc4(step1, key)
        table[(idx, key)] = step2
    except Exception as e:
        table[(idx, key)] = f"[DECODE_ERR:{e}]"
        errors.append(f"0x{idx:03X}|{key}: {e} | encrypted={encrypted[:40]}...")

# ====== 输出结果 ======
print("\n" + "="*60)
print("字符串解密结果")
print("="*60)
for (idx, key), val in sorted(table.items(), key=lambda x: x[0][0]):
    print(f"0x{idx:03X} | {key:6s} => {val}")

if errors:
    print(f"\n===== 错误 ({len(errors)}条) =====")
    for e in errors[:20]:
        print(f"  {e}")

# 关键API
print("\n" + "="*60)
print("关键URL和API")
print("="*60)
for (idx, key), val in sorted(table.items(), key=lambda x: x[0][0]):
    lower = val.lower()
    if any(kw in lower for kw in ['http', 'api', 'kpl', 'stock', 'plate', 'sector', 'tdx', '.com', '.cn', '/', 'fetch', 'json', 'data-', 'code', 'web', 'call', 'kapan']):
        print(f"  {val}")

# 保存
with open(r'c:\tool\RPS市场分析系统\kpl_string_table.txt', 'w', encoding='utf-8') as f:
    for (idx, key), val in sorted(table.items(), key=lambda x: x[0][0]):
        f.write(f"0x{idx:03X} | {key:6s} => {val}\n")

print(f"\n完成。保存到 kpl_string_table.txt")
print(f"成功解码: {len(table) - len(errors)}/{len(table)}")
