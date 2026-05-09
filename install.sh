#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

echo "=== 秘書CLI インストール ==="

# 仮想環境を作成・アクティベート
if [ ! -d "$VENV_DIR" ]; then
    echo "→ 仮想環境を作成..."
    python3 -m venv "$VENV_DIR"
fi

echo "→ パッケージインストール..."
"$VENV_DIR/bin/pip" install -q -r "$SCRIPT_DIR/requirements.txt"

# ~/.local/bin に secretary コマンドを配置
BIN_DIR="$HOME/.local/bin"
mkdir -p "$BIN_DIR"

cat > "$BIN_DIR/secretary" << EOF
#!/bin/bash
exec "$VENV_DIR/bin/python" "$SCRIPT_DIR/secretary.py" "\$@"
EOF
chmod +x "$BIN_DIR/secretary"

# PATH確認
if ! echo "$PATH" | grep -q "$HOME/.local/bin"; then
    echo ""
    echo "⚠️  以下を ~/.zshrc に追加してください:"
    echo '   export PATH="$HOME/.local/bin:$PATH"'
    echo ""
    echo "   追加後: source ~/.zshrc"
fi

echo ""
echo "✓ インストール完了"
echo ""
echo "次のステップ:"
echo "  secretary setup   — Google Calendar APIの設定手順を確認"
echo "  secretary today   — 今日のスケジュール表示（初回は認証ブラウザが開きます）"
