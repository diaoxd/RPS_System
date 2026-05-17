// 反混淆 v2 - 直接提取+运行解码核心逻辑
const fs = require('fs');
const html = fs.readFileSync(
  'C:/tool/Tdx MPV V1.24++/company/开盘啦精选板块直导通达信_反混淆.html',
  'utf-8'
);

const scriptMatch = html.match(/<script>([\s\S]*?)<\/script>/);
const fullScript = scriptMatch[1];

// 提取 _0x1c80 函数体（字符串数组工厂）
const func1c80Match = fullScript.match(/function _0x1c80\(\)\{([\s\S]*?)\n\};/);
const body1c80 = func1c80Match[1];

// 在独立作用域中执行 _0x1c80，获取字符串数组
const getStringArray = new Function(body1c80);

// 获取字符串数组
const stringArray = getStringArray();
console.log(`字符串数组长度: ${stringArray.length}`);

// ============ 提取并实现解码函数 ============

// 从原始代码中提取 _0x186360 (base64 decode + URL decode)
// 这些函数内嵌在 _0x3883 中，我们直接复制实现

function base64Decode(input) {
  const charset = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/=';
  let bin = '';
  let buf = 0, bits = 0;
  for (let i = 0; i < input.length; i++) {
    const idx = charset.indexOf(input[i]);
    if (idx === -1) continue;
    if (idx === 64) break;
    buf = (buf << 6) | idx;
    bits += 6;
    if (bits >= 8) {
      bits -= 8;
      bin += String.fromCharCode((buf >> bits) & 0xFF);
      buf &= (1 << bits) - 1;
    }
  }
  // URL decode (%XX)
  let result = '';
  for (let i = 0; i < bin.length; i++) {
    result += '%' + ('00' + bin.charCodeAt(i).toString(16)).slice(-2);
  }
  return decodeURIComponent(result);
}

function rc4Decrypt(data, key) {
  const S = Array.from({length: 256}, (_, i) => i);
  let j = 0;
  for (let i = 0; i < 256; i++) {
    j = (j + S[i] + key.charCodeAt(i % key.length)) % 256;
    [S[i], S[j]] = [S[j], S[i]];
  }
  let result = '';
  let i = 0; j = 0;
  for (let k = 0; k < data.length; k++) {
    i = (i + 1) % 256;
    j = (j + S[i]) % 256;
    [S[i], S[j]] = [S[j], S[i]];
    result += String.fromCharCode(data.charCodeAt(k) ^ S[(S[i] + S[j]) % 256]);
  }
  return result;
}

// 模拟 _0x3883(index, key) 的解码过程
const BASE_OFFSET = 0x1e5;
function decodeString(index, key) {
  const arrIdx = index - BASE_OFFSET;
  if (arrIdx < 0 || arrIdx >= stringArray.length) {
    return `[OUT_OF_RANGE:${arrIdx}]`;
  }
  const encrypted = stringArray[arrIdx];
  const step1 = base64Decode(encrypted);
  const step2 = rc4Decrypt(step1, key);
  return step2;
}

// ============ 收集所有调用并解码 ============
const callRegex = /(_0x\w+)\(0x([0-9a-fA-F]+)\s*,\s*'([^']*)'\)/g;
const calls = new Map();
let m;
while ((m = callRegex.exec(fullScript)) !== null) {
  const index = parseInt(m[2], 16);
  const key = m[3];
  const callKey = `${index}|${key}`;
  if (!calls.has(callKey)) {
    calls.set(callKey, {index, key});
  }
}

console.log(`找到 ${calls.size} 个唯一 (index, key) 对\n`);

// 解码全部
const table = {};
console.log('========== 字符串解密结果 ==========');
for (const [ck, {index, key}] of calls) {
  const result = decodeString(index, key);
  table[ck] = result;
  console.log(`0x${index.toString(16).padStart(3)} | ${key.padEnd(6)} => "${result}"`);
}

// ============ 关键信息 ============
console.log('\n========== 关键URL/API汇总 ==========');
const keywords = ['http', 'api', 'kpl', 'kapan', 'stock', 'plate', 'sector', 'tdx', 'url', 'fetch', 'json', 'data-', '.com', '.cn', '/'];
for (const [ck, val] of Object.entries(table)) {
  const lower = val.toLowerCase();
  if (keywords.some(kw => lower.includes(kw))) {
    console.log(`  ${val}`);
  }
}

// 保存映射表
let out = '';
for (const [ck, val] of Object.entries(table).sort()) {
  out += `${ck} => ${val}\n`;
}
fs.writeFileSync('c:/tool/RPS市场分析系统/kpl_string_table.txt', out, 'utf-8');
console.log('\n字符串表已保存');
