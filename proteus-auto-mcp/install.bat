@echo off
chcp 936 >nul
cd /d "%~dp0"
where python >nul 2>nul || (echo 没有找到 python，请先安装 Python 3.10 以上版本并加入 PATH & pause & exit /b 1)
if not exist .venv (
    echo 正在创建虚拟环境...
    python -m venv .venv || (echo 创建虚拟环境失败 & pause & exit /b 1)
)
echo 正在安装依赖...
.venv\Scripts\python -m pip install -q -r requirements.txt || (echo 依赖安装失败 & pause & exit /b 1)
.venv\Scripts\python setup.py
pause
