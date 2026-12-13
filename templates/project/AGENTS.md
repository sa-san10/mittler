# {{TITLE}}（Mittler の作品）

Mittler（VS Code の拡張機能として動作する動画エディタ）の作品フォルダです（{{DATE}} 作成）。返答はユーザーの言語で、簡潔に書いてください。
人は編集画面から、エージェントはファイル編集から同じ作品を編集します（ファイルを書き換えると、編集画面が即座に再読み込みします）。

## 作業の入口

1. **作品の共通ルールと依頼別の手順は `.mittler/guide.md` を先に読みます。** Claude Code は `CLAUDE.md` から自動で読み込みます。既に読んでいれば、依頼に該当する手順だけ開きます。
2. `.mittler/env.json` の `docs_dir` から詳しい手順を探します。環境情報やガイドが無ければ、編集画面で `{{TIMELINE}}` を一度開いてもらいます。自動生成された設定・ガイド・中継は直接編集しません。
3. ユーザーの「これ」「ここ」はフックまたは `.mittler/state.json` と `.mittler/current_frame.jpg` で確認します。`annotations_pending` があれば画像を見て、ガイドに従い受領を記録します。

## 正本と中身

- この作品の正本はこのフォルダです。他の PC に写した場合は、どちらが正本かをここへ明記してください。
- Mittler（アプリ本体）は `.mittler/env.json` の `mittler_dir` にあります。作品の作業中にアプリのコードは変更しないでください。

| 場所 | 内容 |
|---|---|
| `{{TIMELINE}}` | **タイムライン**（正本。形式は Mittler の `docs/タイムライン形式.md`） |
| `effects/*.py` | エフェクトのコード（初期は字幕・重ね絵・フェード・色の手直し。追加するときは Mittler の `effects_lib/common/` から写すか新規作成） |
| `characters.json` | 登場キャラ（名前・立ち絵・キャラ設定・声） |
| `pronunciation.json` | セリフの読み辞書（追加するのはユーザーが単語と読みを指定したときだけ） |
| `assets/` | 素材（git 管理外）。images・videos・sfx・bgm・music・voice・fonts・characters・overlays |
| `3d/` | Blender の場面スクリプト（3D を使うとき。無ければ作成） |
| `work/`・`output/` | 作業ファイル・書き出し出力（git 管理外） |
| `.mittler/` | この PC 用のファイル（git 管理外）：`env.json`・`guide.md`・中継スクリプト（`hook.py`・`api.py`・`engine.py`）・編集画面の現在状態（`state.json`・`current_frame.jpg`） |

## この作品での操作

- 指定がなければ編集画面で開いている正本を直接直します。人の編集中は待機します。テストは試しの作品か写しで行い、素材は新しい名前で保存します。
- 画面の操作は `python .mittler/api.py . <コマンド>`、確認用の静止画は `python .mittler/engine.py stills {{TIMELINE}} --at <秒> --out work/stills` を作品フォルダで実行します。
- 重い処理は必ず独立した見張りを付けます。外部送信・導入には事前の許可が必要です。生成は許可された使用量を守ります。
- 指示がなければ、人の変更と AI の変更を分けて作業ごとにコミットします。プッシュは依頼時だけです。
