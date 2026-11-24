# Azureリソース構成案（未承認）

2026-11-24時点。これは**実在リソースの棚卸しではなく設計上の想定**です。

## 論理構成

```text
PC / iPhone / Android (42 actors)
       │ corporate VPN / ExpressRoute (existing shared gateway or new)
       ▼
Private Application Gateway (WAF_v2)
       │ HTTPS / private route
       ▼
Linux App Service: Web UI + API
       ├── Azure Blob Storage  : 原本・派生文書
       ├── Cosmos DB for NoSQL : メタ情報・認可ACL・ジョブ
       ├── Azure AI Search     : 認可付き検索
       └── Azure Service Bus   : 非同期キュー
                    │
                    ▼
           Azure Container Apps Worker
                    ├── Document Intelligence : OCR / 解析
                    └── Azure OpenAI          : 要約 / embedding

支援: Key Vault / Managed Identity / Private Endpoint / Private DNS
      Log Analytics / Application Insights / Azure Monitor
```

### セキュリティ上の必須条件

- Azure PaaSデータプレーンは原則プライベート接続を使用し、公開通信・管理面・認証面・監視面の例外を個別に設計／承認する。
- App ServiceのPrivate Endpoint（受信）とVNet Integration（送信）は別設定。
- 認証はEntra ID、Azureサービス間はManaged Identityを基本とし、ユーザー・部門・役割の文書ACLをアプリ／API／検索で強制する。
- 機密区分（REQ-073）の正式モデルは未承認。v3.5モックの値を本番正式値として固定しない。
- 同一文書の検索、原本、要約、キャッシュ、ACL撤回後アクセスを一貫して遮断する。
- アクセスログと運用ログに文書本文、トークン、機密認証情報を出力しない。
- CMK利用可否、データ保持期間、DR、RTO/RPO、リージョン、SKU、モデル・クォータは未決。

## 分割方針

- 初期案は App ServiceでWeb/API、Container Appsで要約ワーカーを実装。AKSは当面不要。
- `dev`、`uat`、`prod`は責任境界・データの分離を優先し、共通ネットワーク/監視の再利用は審査後決定。
- IaC (Terraform) は別工程。現段階のJSONインベントリはTerraform plan/applyの結果ではない。

## 出典位置付け

会話上のAzureリソース一覧案、総合試験78要件／REQ-073／REQ-074、2026-11-10「Azure 閉域 Web/AI 基盤 構築・セキュリティ検証実行手順書」を参考に再整理。正式な設計承認・構築証跡ではない。
