# {{TITLE}}（Mittler の作品）

Webプレビューでは、同じ作品のシーンを追加で開き、プレビューを書き出し、ダブルタップでテイクを確認できます。`viewers[].reviewing` は試聴・閲覧中のテイクです。閲覧を採用指示と扱わないでください。

スマホで選んだ箇所の確認には `python .mittler/api.py . web-preview list --json` と `python .mittler/api.py talk.cut.json web-preview state --frame --json` を使います。担当ファイル名に置き換えてください。ページがタイムアウトするときは `localOnly` と配信 PC の Tailscale の **Allow incoming connections** を確認します。起動・終了と接続診断は `docs/Webプレビュー.md` を参照してください。

Mittler（VS Code の拡張機能として動作する動画エディタ）の作品フォルダです（{{DATE}} 作成）。返答はユーザーの言語で、簡潔に書いてください。
人は編集画面から、エージェントはファイル編集から同じ作品を編集します（ファイルを書き換えると、編集画面が即座に再読み込みします）。

**分業時は担当のタイムラインを指定します。** `*.cut.json` が複数あれば、以下の例の `python .mittler/api.py .` は `python .mittler/api.py talk.cut.json` のように担当名へ置き換えます。`.mittler/state.json` の代わりに `python .mittler/api.py talk.cut.json state` で状態とパスを取得し、返された `frame_image` と `annotations_pending` を確認します。担当外の編集・受領・コミットはしません。素材とエフェクトは共有です。作業用の出力先も `work/talk/stills` のように分けます。 番組の構成と一括書き出しは `docs/セットリスト.md` を読みます。

## 重要ルール　失敗テイクの無断編集による検品合格は全面禁止

**動画生成後、失敗したテイクをユーザーの明示的な許可なしに編集し、検品に合格させる行為を全面禁止します。** コピーやタイムライン上の加工で失敗箇所を隠すことも禁止です。生成直後の原本を全編確認し、不合格なら原本を残してテイク ID・問題の時刻・失敗理由を報告してください。許可された修正版は原本と分けて検品します。詳細は `docs/AI/動画化.md` に従います。

**動画生成には、依頼内容とカットに適切なモデルを使います。** ユーザーの指定を優先し、担当の `.cut.json` で各予定の `video.engine` と作品の `settings.video_engine` を確認します。作例や過去のテイクからモデルを決めつけず、指定と設定が食い違う場合や判断できない場合は、生成前にユーザーに確認してください。

## 作業の入口

**動画化予定への共通プロンプトの一括流し込みは禁止です。** `docs/AI/動画化.md` を読み、カットごとに開始画像を開いて、そこから続く動きを `video.prompt` に個別に書きます。実画像と矛盾する指示があれば生成前に直します。

動画化予定の `plan_errors` が出たら、`docs/AI/動画化.md` を読み直してください。開始と終了の画像を両方指定するのは原則ルール違反です。どちらを使うか確認し、片方だけにしてから生成します。

1. **作品の共通ルールと依頼別の手順は `.mittler/guide.md` を先に読みます。** Claude Code は `CLAUDE.md` から自動で読み込みます。既に読んでいれば、依頼に該当する手順だけ開きます。
2. `.mittler/env.json` の `docs_dir` から詳しい手順を探します。環境情報やガイドが無ければ、編集画面で `{{TIMELINE}}` を一度開いてもらいます。自動生成された設定・ガイド・中継は直接編集しません。
3. ユーザーの「これ」「ここ」はフックまたは `.mittler/state.json` と `.mittler/current_frame.jpg` で確認します。`annotations_pending` があれば画像を見て、ガイドに従い受領を記録します。

## 正本と中身

- この作品の正本はこのフォルダです。他の PC に写した場合は、どちらが正本かをここへ明記してください。
- Mittler（アプリ本体）は `.mittler/env.json` の `mittler_dir` にあります。作品の作業中にアプリのコードは変更しないでください。

| 場所 | 内容 |
|---|---|
| `{{TIMELINE}}` | **タイムライン**（正本。形式は Mittler の `docs/タイムライン形式.md`） |
| `*.setlist.json` | シーンの再生順（任意。同じタイムラインの再利用可） |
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
