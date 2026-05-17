# -*- coding: utf-8 -*-
"""
核心思路：
1、读取通达信固定位置的统计数据；该统计数据已经通过刷界面程序更新；
2、数据对应关系如下

   板块 RPS（与板块扩展数据序号一致）：
        读取 extdata_1~4、9、12.dat 获取 RPS120、RPS60、RPS20、RPS5、RPS10、涨停家数。
        - RPS120: extdata_1.dat
        - RPS60:  extdata_2.dat
        - RPS20:  extdata_3.dat
        - RPS5:   extdata_4.dat
        - RPS10:  extdata_9.dat
        - 涨停家数: extdata_12.dat（板块内当天涨停的股票数，计数值不参与 /10 缩放）

   个股 RPS（解析逻辑与板块相同，仅文件序号不同）：
        读取 extdata_5~8、10.dat 获取个股 RPS120、RPS60、RPS20、RPS5、RPS10。
        - RPS120: extdata_5.dat
        - RPS60:  extdata_6.dat
        - RPS20:  extdata_7.dat
        - RPS5:   extdata_8.dat
        - RPS10:  extdata_10.dat
   个股换手率（扩展数据第 11 号，与个股 RPS 同结构）：
        - 换手率: extdata_11.dat → 宽表列 turnover_rate（与 code+date 对齐）

   涨停家数计算规则（不同代码段的涨停幅度不同）：
        - ST/*ST 股票:  5%
        - 300/301 创业板: 20%
        - 688 科创板:      20%
        - 8 北交所:       30%
        - 000/001/002/003 深市主板: 10%
        - 600/601/603/605 沪市主板: 10%

   合并宽表前会将 ``code`` 规范为 6 位数字（``normalize_extdata_code_for_merge``），
   再按 (code, date) 合并，避免不同文件里同一证券写法不一致导致多行、与统一 ``stock_code`` 入库冲突。
"""

import os
import re
import struct
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
from project_config import load_project_config, get_cfg


def normalize_extdata_code_for_merge(code: object) -> str:
    """
    将扩展数据 idx/dat 中的 code 规范为 **6 位数字主键**，再做多文件 outer 合并。

    不同文件或通达信版本里，同一证券可能出现不同写法（如 ``000001`` / ``1A0001`` / 带市场前缀等）；
    若按 **原始字符串** 做 ``merge/join``，会拆成多行，归一化入库后又与 ``stock_code`` 统一写法冲突。

    规则与 ``RPS_FINAL_06.block_rps_analysis_service.normalize_board_code_for_db`` 一致（首段连续 6 位数字）。
    """
    if code is None:
        return ""
    s = str(code).strip()
    if not s:
        return ""
    s = s.upper()
    m = re.search(r"(\d{6})", s)
    if m:
        return m.group(1)
    if len(s) > 6:
        s = s[:6]
    return s.zfill(6)


def _normalize_rps_chunk_for_merge(df: pd.DataFrame) -> pd.DataFrame:
    """单周期表：code 列规范化后按 (code,date) 去重（保留最后一条）。"""
    if df is None or df.empty:
        return df
    out = df.copy()
    out["code"] = out["code"].map(normalize_extdata_code_for_merge)
    out = out[out["code"] != ""]
    if out.empty:
        return out
    return out.drop_duplicates(subset=["code", "date"], keep="last")

# 默认扩展数据目录
_CFG = load_project_config()
DEFAULT_EXTDATA_DIR = get_cfg(
    _CFG, 'paths', 'tdx_extdata_dir',
    default=r'C:/tool/Tdx MPV V1.24++/T0002/extdata'
)

RPS_FILE_MAP = {
    'RPS120': ('extdata_1.dat', 'extdata_1.idx'),
    'RPS60':  ('extdata_2.dat', 'extdata_2.idx'),
    'RPS20':  ('extdata_3.dat', 'extdata_3.idx'),
    'RPS10':  ('extdata_9.dat', 'extdata_9.idx'),
    'RPS5':   ('extdata_4.dat', 'extdata_4.idx'),
    'ZTS':    ('extdata_12.dat', 'extdata_12.idx'),  # 板块涨停家数（计数值，不参与 /10 缩放）
}

# 非 RPS 计数字段 —— 读取时不做 0-1000→0-100 缩放
_NON_SCALE_FIELDS = {'ZTS'}

# 个股 RPS：文件 5~8、10 对应 120/60/20/5/10（与板块相同的二进制格式）
STOCK_RPS_FILE_MAP = {
    'RPS120': ('extdata_5.dat', 'extdata_5.idx'),
    'RPS60':  ('extdata_6.dat', 'extdata_6.idx'),
    'RPS20':  ('extdata_7.dat', 'extdata_7.idx'),
    'RPS10':  ('extdata_10.dat', 'extdata_10.idx'),
    'RPS5':   ('extdata_8.dat', 'extdata_8.idx'),
}

# 扩展数据第 11 列：个股换手率（与上表相同二进制结构，见 load_stock_turnover_rate_extdata11）
STOCK_TURNOVER_EXTDATA11 = ('extdata_11.dat', 'extdata_11.idx')


def read_extdata_dat(dat_path, idx_path=None):
    """
    读取单个通达信扩展数据 .dat 文件

    Args:
        dat_path: .dat 文件路径
        idx_path: .idx 索引文件路径，默认根据 dat_path 自动推断

    Returns:
        DataFrame: 列 code, date, value
        - code: 股票代码（6位）
        - date: 日期整数 YYYYMMDD
        - value: 原始值（通达信 0-1000 归一化）
    """
    if idx_path is None:
        idx_path = dat_path.replace('.dat', '.idx')
    if not os.path.exists(idx_path):
        idx_path = dat_path.replace('.dat', '.IDX')
    if not os.path.exists(idx_path):
        raise FileNotFoundError(f"索引文件不存在: {idx_path}")
    if not os.path.exists(dat_path):
        raise FileNotFoundError(f"数据文件不存在: {dat_path}")

    idx_list = []
    with open(idx_path, 'rb') as f:
        while True:
            buf = f.read(29)
            if not buf:
                break
            market, code, _, count = struct.unpack('<H7s16sI', buf)
            code = code.decode('gbk').strip('\x00')
            idx_list.append((code.strip(), count))

    data = []
    with open(dat_path, 'rb') as f:
        for code, count in idx_list:
            for _ in range(count):
                buf = f.read(12)
                if not buf:
                    break
                date_int, time_int, val = struct.unpack('<II f', buf)
                data.append({
                    'code': code,
                    'date': date_int,
                    'value': val
                })

    return pd.DataFrame(data)


def load_all_rps(base_dir=None, scale_0_100=True):
    """
    加载 RPS120、RPS60、RPS20、RPS10（可选）、RPS5 全部数据

    Args:
        base_dir: 扩展数据目录，默认 DEFAULT_EXTDATA_DIR
        scale_0_100: 是否将 value 转为 0-100（通达信存 0-1000，除以10）

    Returns:
        dict: {
            'RPS120': DataFrame(code, date, value),
            'RPS60':  DataFrame(code, date, value),
            'RPS20':  DataFrame(code, date, value),
            'RPS5':   DataFrame(code, date, value),
            （若配置了 extdata_9）'RPS10': ...
        }
        若某文件不存在则跳过，不包含在返回的 dict 中。
    """
    base_dir = base_dir or DEFAULT_EXTDATA_DIR
    result = {}

    for name, (dat_name, idx_name) in RPS_FILE_MAP.items():
        dat_path = os.path.join(base_dir, dat_name)
        idx_path = os.path.join(base_dir, idx_name)
        if not os.path.exists(dat_path):
            print(f"警告: 文件不存在 {dat_path}，跳过 {name}")
            continue
        try:
            df = read_extdata_dat(dat_path, idx_path)
            if scale_0_100 and name not in _NON_SCALE_FIELDS:
                df['value'] = (df['value'] / 10).clip(0, 100)
            df = df.rename(columns={'value': name})
            result[name] = df
        except Exception as e:
            print(f"警告: 读取 {name} 失败: {e}")

    return result


def _read_one_stock_rps_file(args):
    """供多线程读取单个股 RPS 文件；返回 (name, DataFrame|None, err_msg|None)。"""
    name, dat_path, idx_path, scale_0_100 = args
    try:
        df = read_extdata_dat(dat_path, idx_path)
        if scale_0_100:
            df["value"] = (df["value"] / 10).clip(0, 100)
        df = df.rename(columns={"value": name})
        return name, df, None
    except Exception as e:
        return name, None, str(e)


def load_all_stock_rps(base_dir=None, scale_0_100=True):
    """
    加载个股 RPS120、RPS60、RPS20、RPS10（可选）、RPS5（extdata_5~8、10），逻辑同 load_all_rps。

    extdata 体量较大时，多文件 **并行读取**（线程，主要释放磁盘 I/O 等待），缩短总耗时。

    Returns:
        dict: {
            'RPS120': DataFrame(code, date, value),
            ...
        }
        若某文件不存在则跳过，不包含在返回的 dict 中。
    """
    base_dir = base_dir or DEFAULT_EXTDATA_DIR
    tasks = []
    for name, (dat_name, idx_name) in STOCK_RPS_FILE_MAP.items():
        dat_path = os.path.join(base_dir, dat_name)
        idx_path = os.path.join(base_dir, idx_name)
        if not os.path.exists(dat_path):
            print(f"警告: 文件不存在 {dat_path}，跳过个股 {name}")
            continue
        tasks.append((name, dat_path, idx_path, scale_0_100))

    result = {}
    if not tasks:
        return result

    max_workers = min(5, len(tasks))
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futures = {ex.submit(_read_one_stock_rps_file, t): t[0] for t in tasks}
        for fut in as_completed(futures):
            name, df, err = fut.result()
            if err is not None:
                print(f"警告: 读取个股 {name} 失败: {err}")
            elif df is not None:
                result[name] = df

    return result


def load_stock_turnover_rate_extdata11(base_dir=None, scale_like_rps: bool = False):
    """
    读取个股扩展数据第 11 号（extdata_11）作为换手率。

    通达信存储为与 RPS 相同的二进制行：date, time, float value。
    默认 **不** 做 /10 缩放；若公式按与 RPS 相同的 0~1000 存百分数，可设 scale_like_rps=True（仅除以 10，不 clip）。

    Returns:
        DataFrame(code, date, turnover_rate)，文件不存在则 None。
    """
    base_dir = base_dir or DEFAULT_EXTDATA_DIR
    dat_name, idx_name = STOCK_TURNOVER_EXTDATA11
    dat_path = os.path.join(base_dir, dat_name)
    idx_path = os.path.join(base_dir, idx_name)
    if not os.path.exists(dat_path):
        return None
    try:
        df = read_extdata_dat(dat_path, idx_path)
    except (OSError, FileNotFoundError, ValueError):
        return None
    if df.empty:
        return df.rename(columns={'value': 'turnover_rate'})
    if scale_like_rps:
        df = df.copy()
        df['value'] = df['value'] / 10.0
    df = df.rename(columns={'value': 'turnover_rate'})
    if not df.empty:
        df = df.drop_duplicates(subset=["code", "date"], keep="last")
    return df


def load_all_rps_merged(base_dir=None, scale_0_100=True):
    """
    加载全部 RPS 数据并合并为宽表

    Returns:
        DataFrame: 列 code, date, RPS120, RPS60, RPS20, RPS10（若有）, RPS5
        按 code, date 合并，缺失值为 NaN
    """
    rps_dict = load_all_rps(base_dir, scale_0_100)
    if not rps_dict:
        return pd.DataFrame()

    merged = None
    for name, df in rps_dict.items():
        df = _normalize_rps_chunk_for_merge(df[["code", "date", name]])
        if df.empty:
            continue
        if merged is None:
            merged = df
        else:
            merged = merged.merge(df, on=["code", "date"], how="outer")

    if merged is None:
        return pd.DataFrame()
    return merged.sort_values(["code", "date"]).reset_index(drop=True)


def load_all_stock_rps_merged(base_dir=None, scale_0_100=True):
    """
    加载全部个股 RPS 并合并为宽表。

    使用 (code,date) 多级索引 **outer join** 替代多次 ``merge``，减少中间大表与重复排序开销。
    合并前对各文件 ``code`` 做 **6 位规范化**，与 ``stock_rps_daily.stock_code`` 一致。
    若存在 extdata_11.dat，则左并入列 turnover_rate（扩展数据第 11 列，换手率）。

    Returns:
        DataFrame: 列 code, date, RPS120, RPS60, RPS20, RPS10（若有）, RPS5, turnover_rate（若有）
        按规范化后的 code, date 合并，缺失值为 NaN
    """
    base_dir = base_dir or DEFAULT_EXTDATA_DIR
    rps_dict = load_all_stock_rps(base_dir, scale_0_100)
    if not rps_dict:
        return pd.DataFrame()

    order = ("RPS120", "RPS60", "RPS20", "RPS10", "RPS5")
    parts = []
    for key in order:
        if key not in rps_dict:
            continue
        chunk = _normalize_rps_chunk_for_merge(rps_dict[key][["code", "date", key]])
        if not chunk.empty:
            parts.append(chunk)

    if not parts:
        return pd.DataFrame()

    merged = parts[0].set_index(["code", "date"])
    for df in parts[1:]:
        merged = merged.join(df.set_index(["code", "date"]), how="outer")
    merged = merged.reset_index().sort_values(["code", "date"], kind="mergesort").reset_index(drop=True)

    _scale_t = os.environ.get("TDX_EXT11_TURNOVER_DIV10", "").strip().lower() in ("1", "true", "yes")
    tdf = load_stock_turnover_rate_extdata11(base_dir, scale_like_rps=_scale_t)
    if tdf is not None and not tdf.empty:
        tdf = _normalize_rps_chunk_for_merge(tdf)
        merged = merged.merge(tdf, on=["code", "date"], how="left")

    return merged


# ============================================================
# 涨停家数（ZTS）计算
# ============================================================

# 各代码段的涨停幅度
def get_limit_up_threshold(code: str, name: str = "") -> float:
    """
    根据股票代码和名称返回涨停幅度（小数，如 0.10 表示 10%）。

    规则：
        - ST / *ST:  0.05（5%）
        - 300/301:   0.20（创业板 20%）
        - 688:       0.20（科创板 20%）
        - 8 开头:     0.30（北交所 30%）
        - 其他:       0.10（主板 10%）
    """
    name_upper = str(name).upper().strip()
    if 'ST' in name_upper:
        return 0.05

    code = str(code).strip()
    if code.startswith(('300', '301')):
        return 0.20
    if code.startswith('688'):
        return 0.20
    if code.startswith('8'):
        return 0.30
    return 0.10


def _is_limit_up(row, threshold: float) -> bool:
    """判断单日是否涨停：收盘价 >= 涨停价（四舍五入到分）"""
    prev_close = row.get("prev_close", row.get("Close", 0))
    if prev_close is None or prev_close <= 0:
        return False
    limit_price = round(prev_close * (1.0 + threshold), 2)
    close = row.get("Close", 0)
    return float(close) >= limit_price


def detect_limit_up_dates(df, code: str = "", name: str = "") -> pd.DataFrame:
    """
    对单只股票的日线 DataFrame 检测涨停日。

    参数
    ----------
    df : pd.DataFrame
        含 Close, prev_close 列，index 为 date
    code : 股票代码（6 位数字串）
    name : 股票名称（用于 ST 判断）

    返回
    -------
    pd.DataFrame
        只保留涨停日的行，列同原 df 外加 limit_up=1
    """
    threshold = get_limit_up_threshold(code, name)
    df = df.copy()
    df["limit_up"] = df.apply(lambda row: 1 if _is_limit_up(row, threshold) else 0, axis=1)
    return df[df["limit_up"] == 1]


def compute_board_limit_up_count_batch(stock_data: dict, board_stock_map: dict) -> pd.DataFrame:
    """
    批量计算每个板块每天的涨停家数。

    参数
    ----------
    stock_data : dict
        {code: DataFrame}，每只股票的日线数据，需含 Close, prev_close 列，index 为 date。
        可附带 _name 属性或通过 data_loader 加载（parse_single_file 返回 name）。
    board_stock_map : dict
        {board_code: {date_str: [stock_codes]}}  或  {board_code: [stock_codes]}（跨日期复用）
        板块→成分股映射，来自 BlockPoolSelector._mapping_cache 的结构。

    返回
    -------
    pd.DataFrame
        列 code（板块代码）, date（YYYYMMDD int）, ZTS（涨停家数 int）
        按 code, date 排序
    """
    # 先为每只股票检测涨停日：{(code, date_int): True}
    limit_up_set = set()
    for code, df in stock_data.items():
        if df is None or df.empty:
            continue
        name = df.attrs.get("name", "")
        threshold = get_limit_up_threshold(code, name)
        for idx, row in df.iterrows():
            if _is_limit_up(row, threshold):
                try:
                    d = pd.Timestamp(idx).strftime("%Y%m%d")
                except Exception:
                    d = str(idx)[:8]
                limit_up_set.add((code, int(d)))

    if not limit_up_set:
        return pd.DataFrame(columns=["code", "date", "ZTS"])

    # 按板块汇总
    rows = []
    for board_code, mapping in board_stock_map.items():
        # 兼容两种 mapping 格式
        if isinstance(mapping, dict):
            # {date_str: [stock_codes]}
            by_date = {}
            for d, stocks in mapping.items():
                if d == "_fallback":
                    continue
                try:
                    d_int = int(str(d).replace("-", "")[:8])
                except ValueError:
                    continue
                by_date[d_int] = stocks

            for d_int, stocks in by_date.items():
                count = sum(1 for s in stocks if (s, d_int) in limit_up_set)
                if count > 0:
                    rows.append({"code": board_code, "date": d_int, "ZTS": count})
        elif isinstance(mapping, list):
            # [stock_codes] —— 跨日期统一成分股
            # 建立一个反向索引：stock→date
            date_index = {}
            for code, d_int in limit_up_set:
                date_index.setdefault(code, set()).add(d_int)
            # 聚合
            counts = {}
            for stock_code in mapping:
                if stock_code in date_index:
                    for d in date_index[stock_code]:
                        key = (board_code, d)
                        counts[key] = counts.get(key, 0) + 1
            for (bc, d), c in counts.items():
                rows.append({"code": bc, "date": d, "ZTS": c})

    if not rows:
        return pd.DataFrame(columns=["code", "date", "ZTS"])

    result = pd.DataFrame(rows)
    return result.sort_values(["code", "date"]).reset_index(drop=True)


if __name__ == '__main__':
    base = DEFAULT_EXTDATA_DIR
    print(f"读取扩展数据目录: {base}")
    print("-" * 50)

    rps_dict = load_all_rps(base)
    for name, df in rps_dict.items():
        print(f"{name}: {len(df)} 条, 日期范围 {df['date'].min()} ~ {df['date'].max()}")

    print("-" * 50)
    merged = load_all_rps_merged(base)
    if not merged.empty:
        print(f"板块合并后: {len(merged)} 条, 列: {list(merged.columns)}")
        if 'ZTS' in merged.columns:
            zts_nonzero = merged[merged['ZTS'] > 0]
            print(f"  涨停家数(ZTS)非零记录: {len(zts_nonzero)} 条")
            if not zts_nonzero.empty:
                print(zts_nonzero.tail(20))
        print(merged.tail(10))

    print("-" * 50)
    stock_dict = load_all_stock_rps(base)
    for name, df in stock_dict.items():
        print(f"个股 {name}: {len(df)} 条, 日期范围 {df['date'].min()} ~ {df['date'].max()}")
    stock_merged = load_all_stock_rps_merged(base)
    if not stock_merged.empty:
        print(f"个股合并后: {len(stock_merged)} 条")
        print(stock_merged.tail(20))