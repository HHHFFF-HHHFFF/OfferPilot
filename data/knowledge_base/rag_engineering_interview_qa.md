# 混合 RAG 工程优化与 Agent 评测面试高频问答

## 1. 混合检索与 RRF + Rerank 链路设计
- 纯向量检索对专有名词、错误码、函数名和精确型号不敏感；纯关键词 BM25 对语义同义改写召回率低。
- 生产推荐双路召回：Chroma 语义向量 Top-20 + SQLite FTS5 BM25 Top-20 → RRF（Reciprocal Rank Fusion，`k=60`）去量纲融合 Top-10 → Cross-Encoder / `qwen3-rerank` 精排 Top-3。
- 知识入库必须做 Chunk 级 SHA-256 内容哈希去重与稳定向量 ID，避免单批次失败导致整份文档重复向量化；并支持单片段失败重试与入库前提示注入扫描。

## 2. 上下文工程与工具输出压缩（Compaction）
- 外部网页抓取或长日志读取容易单次返回上万字符，直接塞进历史消息会挤占推理空间。
- 实践策略：设置工具返回长度阈值（如 2,400 字符），超出时做结构化截断/摘要压缩并保留原文引用；对来自外部网页的内容统一添加 `<untrusted_tool_output>` 边界隔离并执行 PII 脱敏。

## 3. 非确定性 Agent 的评测体系
- 检索层：固定标注集跑四策略消融，输出 Recall@3/5/10、MRR、nDCG。
- Agent 编排层：构建 Trajectory 离线评测集，量化 Skill 命中率、Tool 选择准确率、参数 Schema 合法率、渐进式加载的 Input Token 节省率、并发 Fan-out 延迟降幅、安全拦截率与 Verifier 幻觉检出率。
