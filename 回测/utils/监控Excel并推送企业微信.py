# -*- coding: utf-8 -*-
r"""
监控Excel文件变化并推送新增内容到企业微信
监控 C:\stock\tuisong.xlsx 文件，当检测到新增内容时，通过企业微信机器人推送通知
"""
import os
import sys
import time
import json
import hashlib
import pandas as pd
import requests
from pathlib import Path
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
import logging
from datetime import datetime

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('Excel监控日志.txt', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 配置信息
EXCEL_FILE = r'C:\stock\tuisong.xlsx'
WEBHOOK_URL = 'https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=0368123f-2aa3-4d68-8d62-b729826c1045'
STATE_FILE = 'excel_state.json'  # 保存上次文件状态的JSON文件


class ExcelMonitorHandler(FileSystemEventHandler):
    """Excel文件监控处理器"""
    
    def __init__(self):
        self.last_state = self.load_state()
        self.processing = False  # 防止重复处理
        self.target_file = os.path.normpath(EXCEL_FILE).lower()  # 目标文件路径（标准化并转小写）
    
    def is_temp_file(self, file_path):
        """判断是否是临时文件"""
        file_name = os.path.basename(file_path)
        # Excel临时文件通常以 ~$ 开头
        if file_name.startswith('~$'):
            return True
        # 其他常见的临时文件模式
        if file_name.startswith('.~') or file_name.endswith('.tmp'):
            return True
        return False
    
    def is_target_file(self, file_path):
        """判断是否是目标监控文件"""
        normalized_path = os.path.normpath(file_path).lower()
        return normalized_path == self.target_file
        
    def load_state(self):
        """加载上次的文件状态"""
        if os.path.exists(STATE_FILE):
            try:
                with open(STATE_FILE, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"加载状态文件失败: {e}")
        return {
            'last_hash': None,
            'last_row_count': 0,
            'last_data_hash': None
        }
    
    def save_state(self, state):
        """保存当前文件状态"""
        try:
            with open(STATE_FILE, 'w', encoding='utf-8') as f:
                json.dump(state, f, ensure_ascii=False, indent=2)
            self.last_state = state
        except Exception as e:
            logger.error(f"保存状态文件失败: {e}")
    
    def get_file_hash(self, file_path):
        """获取文件的MD5哈希值"""
        try:
            with open(file_path, 'rb') as f:
                return hashlib.md5(f.read()).hexdigest()
        except Exception as e:
            logger.error(f"计算文件哈希失败: {e}")
            return None
    
    def get_data_hash(self, df):
        """获取数据内容的哈希值（用于检测数据变化）"""
        try:
            # 将DataFrame转换为字符串并计算哈希
            data_str = df.to_string()
            return hashlib.md5(data_str.encode('utf-8')).hexdigest()
        except Exception as e:
            logger.error(f"计算数据哈希失败: {e}")
            return None
    
    def read_excel_safe(self, file_path):
        """安全地读取Excel文件"""
        max_retries = 5
        retry_delay = 0.5
        
        for attempt in range(max_retries):
            try:
                # 检查文件是否存在
                if not os.path.exists(file_path):
                    logger.warning(f"文件不存在: {file_path}")
                    return None
                
                # 尝试读取Excel文件
                df = pd.read_excel(file_path, engine='openpyxl')
                return df
            except PermissionError:
                # 文件可能正在被其他程序使用，等待后重试
                if attempt < max_retries - 1:
                    logger.debug(f"文件被占用，等待 {retry_delay:.1f} 秒后重试 ({attempt + 1}/{max_retries})...")
                    time.sleep(retry_delay)
                    retry_delay = min(retry_delay * 1.5, 3)  # 逐渐增加延迟，但不超过3秒
                else:
                    logger.warning("文件被占用，无法读取（可能正在被Excel编辑）")
                    return None
            except Exception as e:
                # 如果是最后一次尝试，记录错误
                if attempt == max_retries - 1:
                    logger.error(f"读取Excel文件失败: {e}")
                else:
                    logger.debug(f"读取Excel文件失败，重试中: {e}")
                    time.sleep(retry_delay)
                return None
        
        return None
    
    def find_new_rows(self, old_df, new_df):
        """找出新增的行"""
        if old_df is None or old_df.empty:
            # 如果旧数据为空，返回所有新数据
            return new_df
        
        if new_df.empty:
            return pd.DataFrame()
        
        # 如果列数不同，无法比较，返回所有新数据
        if len(old_df.columns) != len(new_df.columns):
            logger.warning("列数发生变化，返回所有新数据")
            return new_df
        
        # 尝试找到唯一标识列（通常是第一列或包含唯一值的列）
        # 这里使用所有列的组合作为唯一标识
        try:
            # 将DataFrame转换为元组列表进行比较
            old_rows = set(tuple(row) for row in old_df.values)
            new_rows = set(tuple(row) for row in new_df.values)
            
            # 找出新增的行
            added_rows = new_rows - old_rows
            
            if not added_rows:
                return pd.DataFrame()
            
            # 将新增的行转换回DataFrame
            new_data = []
            for row_tuple in added_rows:
                new_data.append(list(row_tuple))
            
            new_df_result = pd.DataFrame(new_data, columns=new_df.columns)
            return new_df_result
            
        except Exception as e:
            logger.error(f"比较数据失败: {e}")
            # 如果比较失败，返回所有新数据
            return new_df
    
    def format_dataframe_to_text(self, df, max_rows=20):
        """将DataFrame格式化为文本消息"""
        if df.empty:
            return "无新增数据"
        
        # 限制显示的行数
        display_df = df.head(max_rows)
        
        # 转换为文本格式
        lines = []
        lines.append("📊 **新增数据：**\n")
        
        # 添加表头
        headers = " | ".join(str(col) for col in display_df.columns)
        lines.append(f"| {headers} |")
        lines.append("|" + "|".join(["---"] * len(display_df.columns)) + "|")
        
        # 添加数据行
        for idx, row in display_df.iterrows():
            row_data = " | ".join(str(val) if pd.notna(val) else "" for val in row)
            lines.append(f"| {row_data} |")
        
        if len(df) > max_rows:
            lines.append(f"\n... 还有 {len(df) - max_rows} 行数据未显示")
        
        return "\n".join(lines)
    
    def send_wechat_message(self, content):
        """发送企业微信消息"""
        try:
            # 企业微信支持Markdown格式
            message = {
                "msgtype": "markdown",
                "markdown": {
                    "content": content
                }
            }
            
            response = requests.post(
                WEBHOOK_URL,
                json=message,
                timeout=10
            )
            
            result = response.json()
            
            if result.get('errcode') == 0:
                logger.info("企业微信消息发送成功")
                return True
            else:
                logger.error(f"企业微信消息发送失败: {result.get('errmsg', '未知错误')}")
                return False
                
        except Exception as e:
            logger.error(f"发送企业微信消息时出错: {e}")
            return False
    
    def process_excel_file(self, file_path):
        """处理Excel文件变化"""
        if self.processing:
            logger.debug("正在处理中，跳过本次事件")
            return
        
        if not os.path.exists(file_path):
            logger.warning(f"文件不存在: {file_path}")
            return
        
        self.processing = True
        
        try:
            # 读取当前Excel文件
            current_df = self.read_excel_safe(file_path)
            if current_df is None:
                return
            
            current_row_count = len(current_df)
            current_file_hash = self.get_file_hash(file_path)
            current_data_hash = self.get_data_hash(current_df)
            
            # 检查是否有变化
            if self.last_state['last_hash'] == current_file_hash:
                logger.debug("文件内容未变化（文件哈希相同）")
                return
            
            # 读取上次保存的数据
            old_df = None
            if self.last_state.get('last_data'):
                try:
                    old_df = pd.DataFrame(self.last_state['last_data'])
                except Exception as e:
                    logger.warning(f"恢复上次数据失败: {e}")
            
            # 找出新增的行
            new_rows_df = self.find_new_rows(old_df, current_df)
            
            if new_rows_df.empty:
                logger.info("未检测到新增数据")
                # 即使没有新增数据，也更新状态（可能是数据被修改了）
                new_state = {
                    'last_hash': current_file_hash,
                    'last_row_count': current_row_count,
                    'last_data_hash': current_data_hash,
                    'last_data': current_df.to_dict('records')
                }
                self.save_state(new_state)
                return
            
            # 有新增数据，发送通知
            logger.info(f"检测到 {len(new_rows_df)} 行新增数据")
            
            # 格式化消息
            timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            message_content = f"""# 📈 Excel数据更新通知

**更新时间：** {timestamp}
**文件路径：** `{file_path}`
**新增行数：** {len(new_rows_df)}

{self.format_dataframe_to_text(new_rows_df)}
"""
            
            # 发送企业微信消息
            if self.send_wechat_message(message_content):
                logger.info("新增数据已成功推送到企业微信")
            else:
                logger.warning("推送企业微信消息失败，但数据已更新")
            
            # 保存当前状态
            new_state = {
                'last_hash': current_file_hash,
                'last_row_count': current_row_count,
                'last_data_hash': current_data_hash,
                'last_data': current_df.to_dict('records')
            }
            self.save_state(new_state)
            
        except Exception as e:
            logger.error(f"处理Excel文件时出错: {e}", exc_info=True)
        finally:
            self.processing = False
    
    def on_modified(self, event):
        """文件修改事件处理"""
        if event.is_directory:
            return
        
        # 过滤临时文件
        if self.is_temp_file(event.src_path):
            logger.debug(f"忽略临时文件: {event.src_path}")
            return
        
        # 只处理目标文件
        if not self.is_target_file(event.src_path):
            return
        
        logger.info(f"检测到目标文件变化: {event.src_path}")
        # 延迟处理，等待文件写入完成（Excel保存需要时间）
        time.sleep(1)
        self.process_excel_file(event.src_path)
    
    def on_created(self, event):
        """文件创建事件处理"""
        if event.is_directory:
            return
        
        # 过滤临时文件
        if self.is_temp_file(event.src_path):
            logger.debug(f"忽略临时文件: {event.src_path}")
            return
        
        # 只处理目标文件
        if not self.is_target_file(event.src_path):
            return
        
        logger.info(f"检测到目标文件创建: {event.src_path}")
        time.sleep(1)
        self.process_excel_file(event.src_path)


def main():
    """主函数"""
    logger.info("=" * 60)
    logger.info("Excel文件监控服务启动")
    logger.info("=" * 60)
    logger.info(f"监控文件: {EXCEL_FILE}")
    logger.info(f"Webhook地址: {WEBHOOK_URL}")
    logger.info("=" * 60)
    
    # 检查文件是否存在
    if not os.path.exists(EXCEL_FILE):
        logger.warning(f"监控文件不存在: {EXCEL_FILE}")
        logger.info("等待文件创建...")
    else:
        logger.info("监控文件已存在，开始初始化...")
        # 初始化时处理一次，建立初始状态
        handler = ExcelMonitorHandler()
        handler.process_excel_file(EXCEL_FILE)
    
    # 创建监控器
    event_handler = ExcelMonitorHandler()
    observer = Observer()
    
    # 监控文件所在目录
    watch_dir = os.path.dirname(EXCEL_FILE)
    if not os.path.exists(watch_dir):
        logger.error(f"监控目录不存在: {watch_dir}")
        return
    
    observer.schedule(event_handler, watch_dir, recursive=False)
    observer.start()
    
    logger.info(f"开始监控目录: {watch_dir}")
    logger.info("按 Ctrl+C 停止监控")
    
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("收到停止信号，正在关闭监控...")
        observer.stop()
    
    observer.join()
    logger.info("监控服务已停止")


if __name__ == "__main__":
    main()

