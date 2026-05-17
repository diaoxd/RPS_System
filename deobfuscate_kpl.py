"""
反混淆 jsjiami.com.v7 加密的JS代码
提取字符串表，用RC4+Base64解密，然后替换代码中的密文引用
"""
import re
import sys
import base64

def decode_base64_url(s):
    """jsjiami custom base64 + URL decode"""
    charset = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/='
    result = ''
    buf = 0
    bits = 0
    for ch in s:
        idx = charset.find(ch)
        if idx == -1:
            continue
        if idx == 64:  # '='
            break
        buf = (buf << 6) | idx
        bits += 6
        if bits >= 8:
            bits -= 8
            result += chr((buf >> bits) & 0xFF)
            buf &= (1 << bits) - 1
    # URL decode (%XX)
    decoded = ''
    i = 0
    while i < len(result):
        if result[i] == '%' and i + 2 < len(result):
            decoded += chr(int(result[i+1:i+3], 16))
            i += 3
        else:
            decoded += result[i]
            i += 1
    return decoded

def rc4_decrypt(data, key):
    """RC4 decryption"""
    S = list(range(256))
    j = 0
    for i in range(256):
        j = (j + S[i] + ord(key[i % len(key)])) % 256
        S[i], S[j] = S[j], S[i]

    result = ''
    i = j = 0
    for byte in data:
        i = (i + 1) % 256
        j = (j + S[i]) % 256
        S[i], S[j] = S[j], S[i]
        result += chr(ord(byte) ^ S[(S[i] + S[j]) % 256])
    return result

# 读取HTML
with open(r'C:\tool\Tdx MPV V1.24++\company\开盘啦精选板块直导通达信_反混淆.html', 'r', encoding='utf-8') as f:
    html = f.read()

# 提取script内容
script_match = re.search(r'<script>(.*?)</script>', html, re.DOTALL)
script = script_match.group(1)

# 提取字符串数组 - 找到 _0x1c80 函数中的数组
# 先找到 const _0x5a077e = ...
# 实际上字符串数组在 _0x1c80 函数返回的 IIFE 中
# 格式: const _0x5a077e=(function(){return['...','...',...].concat([...])...}())

# 提取所有字符串数组元素（单引号内，用逗号分隔）
# 解析整个 return 表达式中的字符串字面量
def extract_string_array(script):
    """提取 _0x5a077e 数组中的所有加密字符串"""
    # 找到 _0x1c80 函数
    func_match = re.search(r'function _0x1c80\(\)\s*\{', script)
    if not func_match:
        return None

    start = func_match.start()
    # 找到匹配的闭合括号
    depth = 0
    pos = script.index('{', start)
    for i in range(pos, len(script)):
        if script[i] == '{':
            depth += 1
        elif script[i] == '}':
            depth -= 1
            if depth == 0:
                end = i + 1
                break

    func_body = script[start:end]

    # 提取所有单引号字符串
    strings = []
    # 用正则匹配单引号内的字符串
    pattern = re.compile(r"'([^']*(?:\\'[^']*)*)'")
    for m in pattern.finditer(func_body):
        s = m.group(1)
        # 跳过明显的非加密字符串（如 'replace' 的参数）
        strings.append(s)

    return strings, func_body

strings, func_body = extract_string_array(script)

if not strings:
    print("无法提取字符串数组")
    sys.exit(1)

print(f"提取到 {len(strings)} 个加密字符串\n")

# jsjiami.com.v7 的字符串解码方式:
# 1. 用 split('') → reverse('v') → join('') 重建原字符串
#    即: 按空字符分割 → 反转数组中v的位置 → 重新连接
# 实际上这等价于: 把字符串按字符分割，找到 'v' 字符位置，反转那部分，再连接
#
# 仔细看代码:
# _0x54fcd7 = arguments[0]           // 原始字符串
# _0x54fcd7 = _0x54fcd7.split('')    // 按字符分割成数组
# _0x5c14ff = 'reverse'              //
# _0x54fcd7 = _0x54fcd7.reverse('v') // 按'v'分隔反转
# _0x59acc4 = 'join'                 //
# (0x19b218, _0x54fcd7.join(''))     // 重新连接
#
# 这里 reverse('v') 不是标准数组方法... 但实际上这个函数是在 IIFE 参数里的
# _0x54fcd7.reverse('v') 实际上做的是: 以 'v' 为分隔符把数组分成几段，反转段的顺序
# 然后 join('') 连接所有字符

def decode_string_array_element(s):
    """解码单个字符串数组元素"""
    # Step 1: split by 'v' and reverse segment order
    chars = list(s)
    # Find all positions of 'v' and split
    segments = []
    current = []
    for ch in chars:
        if ch == 'v':
            segments.append(''.join(current))
            current = []
        else:
            current.append(ch)
    segments.append(''.join(current))
    # Reverse segments
    segments.reverse()
    combined = ''.join(segments)

    return combined

# 解码所有字符串
decoded_strings = []
for s in strings:
    try:
        decoded = decode_string_array_element(s)
        decoded_strings.append(decoded)
    except Exception as e:
        decoded_strings.append(f"[ERROR:{e}]")

# 现在用RC4解密每个字符串
# 密钥来自 _0x3883(index, key) 中的 key 参数
# 收集所有使用的 (index, key) 对

# 索引偏移量是 0x1e5 = 485
BASE_OFFSET = 0x1E5

# 找到所有 _0xXXXX(0xNN, 'KEY') 调用
call_pattern = re.compile(r'(_0x\w+)\(0x([0-9a-fA-F]+)\s*,\s*\'([^\']*)\'\)')
calls = {}
for m in call_pattern.finditer(script):
    idx = int(m.group(2), 16)
    key = m.group(3)
    calls[(idx, key)] = True

print(f"找到 {len(calls)} 个唯一 (_0xXXXX(index, key)) 引用\n")

# 对于每个调用，解码对应字符串
# 字符串在 decoded_strings[index - BASE_OFFSET]
string_table = {}
for (idx, key) in calls:
    arr_idx = idx - BASE_OFFSET
    if 0 <= arr_idx < len(decoded_strings):
        decoded = decoded_strings[arr_idx]
        # 现在用RC4解密，密钥是key
        try:
            plain = rc4_decrypt(decoded, key)
            string_table[(idx, key)] = plain
        except Exception as e:
            string_table[(idx, key)] = f"[RC4_ERROR:{e}:{decoded[:30]}...]"
            print(f"  RC4 error for idx=0x{idx:X} key={key}: {e}")
    else:
        string_table[(idx, key)] = f"[OUT_OF_RANGE:{arr_idx}]"

# 打印所有解密结果
print("========== 字符串解密结果 ==========")
for (idx, key), val in sorted(string_table.items(), key=lambda x: x[0][0]):
    print(f"  0x{idx:03X} | {key:6s} => {val}")

# 输出关键API/地址
print("\n========== 关键URL和API ==========")
for (idx, key), val in sorted(string_table.items(), key=lambda x: x[0][0]):
    lower = val.lower()
    if any(kw in lower for kw in ['http', 'api', 'kpl', 'kapan', 'stock', 'plate', 'sector', 'tdx', 'tongdaxin', 'url', 'fetch', 'json', 'list', 'data-']):
        print(f"  {val}")

# 保存完整映射
with open(r'c:\tool\RPS市场分析系统\kpl_string_table.txt', 'w', encoding='utf-8') as f:
    for (idx, key), val in sorted(string_table.items(), key=lambda x: x[0][0]):
        f.write(f"0x{idx:03X} | {key} => {val}\n")

print(f"\n字符串表已保存到 kpl_string_table.txt")
