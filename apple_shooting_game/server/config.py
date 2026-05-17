"""服务端配置"""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, 'game.db')
HOST = '127.0.0.1'
PORT = 5000
DEBUG = True
