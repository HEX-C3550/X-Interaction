#!/bin/bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
umask 077

venv_python=.venv/bin/python
check_python() {
    "$1" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32)' || {
        echo "需要 64 位 Python 3.12，请检查 python3.12 和项目内的 .venv。" >&2
        exit 1
    }
}

if [ "$#" -ne 1 ]; then
    echo "用法：bash macos.sh install | start | stop | check | backup | diagnose" >&2
    exit 2
fi

case "$1" in
    install)
        if [ ! -x "$venv_python" ]; then
            if [ -e .venv ]; then
                echo "已有 .venv 无法使用。请先将它移到别处，保留 local 目录，再重新安装。" >&2
                exit 1
            fi
            check_python python3.12
            python3.12 -m venv .venv
        fi
        check_python "$venv_python"
        "$venv_python" -m pip install --only-binary=:all: -r requirements.txt
        "$venv_python" -m pip check
        echo "安装完成。运行 bash macos.sh start 启动。"
        ;;
    start|stop|check|backup|diagnose)
        if [ ! -x "$venv_python" ]; then
            echo "请先运行 bash macos.sh install" >&2
            exit 1
        fi
        check_python "$venv_python"
        exec "$venv_python" -X utf8 launcher.py "$1"
        ;;
    *)
        echo "未知操作。可用命令：install、start、stop、check、backup、diagnose。" >&2
        exit 2
        ;;
esac
