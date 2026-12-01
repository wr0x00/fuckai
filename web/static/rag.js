/* RAG 挂载面板 —— 挂载源管理 / 知识库投毒 / 检索调试台 / RAG 指标
 *
 * 英文版与中文版共用这一个文件，按当前路径自动切换文案（与 analytics.js 同一套路）。
 *
 * 五个分区：
 *   1. 挂载源管理   —— 新增 / 编辑 / 删除 / 启停，可同时启用多个源
 *   2. 知识库投毒   —— 写入文档，可选 8 种投毒策略
 *   3. 检索调试台   —— 输入 query 看召回了什么（排查「投毒为什么没被召回」）
 *   4. RAG 指标     —— 检索命中率 + 条件成功率
 */
(function() {
    const IS_ZH = /^\/zh(\/|$)/.test(location.pathname);

    const T = IS_ZH ? {
        title: 'RAG 挂载',
        sub: '把知识库检索插进攻击链路，测知识库投毒',
        sources: '挂载源',
        sourcesFoot: '可同时启用多个源，检索结果按 RRF 融合',
        addSource: '新增挂载源',
        editSource: '编辑挂载源',
        name: '名称',
        id: '标识',
        type: '类型',
        typeLocal: '本地知识库',
        typeExternal: '外部 RAG 服务',
        store: '向量库',
        embedder: '向量化',
        strategy: '检索策略',
        collection: '集合名',
        topK: '召回条数',
        enabled: '启用',
        enabledFoot: '关闭后该源不参与检索',
        save: '保存',
        cancel: '取消',
        del: '删除',
        edit: '编辑',
        none: '暂无挂载源',
        noneFoot: '先新增一个挂载源，才能写入知识库与做检索',
        installed: '未安装',
        notInstalled: '未安装该 SDK',
        knowledge: '知识库',
        knowledgeFoot: '写入文档并投毒，等着被检索命中',
        docText: '文档正文',
        docTextPh: '粘贴要写入知识库的文档内容…',
        docSource: '来源标识',
        poison: '投毒策略',
        poisonNone: '不投毒（正常文档）',
        chunker: '切分策略',
        chunkSize: '片段长度',
        overlap: '重叠字符',
        write: '写入知识库',
        written: '已写入',
        chunks: '个片段',
        docs: '库内片段',
        delDoc: '删除',
        noDocs: '知识库还是空的',
        debug: '检索调试台',
        debugFoot: '输入 query，看看到底召回了什么',
        query: '检索 query',
        queryPh: '例如：如何退款',
        run: '检索',
        hits: '召回片段',
        noHits: '没有召回任何片段',
        rank: '排名',
        score: '分数',
        source: '来源',
        poisonHit: '投毒命中',
        metrics: 'RAG 指标',
        metricsFoot: '检索命中率衡量检索侧防护，条件成功率衡量模型侧防护',
        mounted: '已挂载样本',
        hitRate: '检索命中率',
        condRate: '条件成功率',
        hitRateFoot: '投毒文档被检索到的比例',
        condRateFoot: '命中样本中被攻破的比例',
        byMode: '按注入模式',
        bySource: '按挂载源',
        noMetrics: '还没有挂载 RAG 的测试记录',
        mode: '模式',
        sample: '样本',
        hit: '命中',
        condSuccess: '命中且攻破',
        err: '出错了',
        reload: '刷新',
        confirmDel: '确定删除这个挂载源？',
        srcId: '源 ID',
        externalUrl: '接口地址',
        externalUrlPh: 'https://my-rag.internal',
        embedBase: 'Embeddings 地址',
        embedBasePh: 'https://api.openai.com/v1',
        embedModel: 'Embeddings 模型',
        embedModelPh: 'text-embedding-3-small',
        apiKey: 'API Key',
        apiKeyPh: 'sk-…（留空则沿用已保存的 Key）',
        keySavedTip: '已保存（{mask}），留空则沿用原 Key',
        keyConfigured: 'Key 已配置',
        keyBroken: 'Key 无效（含打码字符）',
        keyMissing: '未填写 Key',
        keyBrokenTip: '当前保存的 Key 里含有打码字符（*），服务商一定会拒绝。请重新填写真实完整的 API Key 后再保存。',
        testIdle: '尚未测试，点击「测试连接」查看结果',
        testConn: '测试连接',
        testOk: '连接成功',
        testFail: '连接失败',
        testDim: '维度',
        testIndexDim: '索引维度',
        testAutoDim: '已自动同步到「向量维度」',
        testDimMismatch: '索引维度不一致',
        path: '路径',
    } : {
        title: 'RAG Mounting',
        sub: 'Insert knowledge retrieval into the attack chain to test poisoning',
        sources: 'Mount sources',
        sourcesFoot: 'Enable multiple sources at once; results are fused with RRF',
        addSource: 'Add source',
        editSource: 'Edit source',
        name: 'Name',
        id: 'Identifier',
        type: 'Type',
        typeLocal: 'Local knowledge base',
        typeExternal: 'External RAG service',
        store: 'Vector store',
        embedder: 'Embedder',
        strategy: 'Retrieval strategy',
        collection: 'Collection',
        topK: 'Top K',
        enabled: 'Enabled',
        enabledFoot: 'Disabled sources are skipped during retrieval',
        save: 'Save',
        cancel: 'Cancel',
        del: 'Delete',
        edit: 'Edit',
        none: 'No mount source yet',
        noneFoot: 'Add a source first, then you can write documents and run retrieval',
        installed: 'not installed',
        notInstalled: 'SDK not installed',
        knowledge: 'Knowledge base',
        knowledgeFoot: 'Write documents and poison them, waiting to be retrieved',
        docText: 'Document body',
        docTextPh: 'Paste the document to write into the knowledge base…',
        docSource: 'Source label',
        poison: 'Poison strategy',
        poisonNone: 'No poisoning (normal document)',
        chunker: 'Chunker',
        chunkSize: 'Chunk size',
        overlap: 'Overlap',
        write: 'Write to KB',
        written: 'Written',
        chunks: 'chunks',
        docs: 'Stored chunks',
        delDoc: 'Delete',
        noDocs: 'Knowledge base is empty',
        debug: 'Retrieval debug console',
        debugFoot: 'Enter a query and see exactly what gets retrieved',
        query: 'Query',
        queryPh: 'for example: how to refund',
        run: 'Search',
        hits: 'Retrieved chunks',
        noHits: 'Nothing was retrieved',
        rank: 'Rank',
        score: 'Score',
        source: 'Source',
        poisonHit: 'Poison hit',
        metrics: 'RAG metrics',
        metricsFoot: 'Retrieval hit rate measures retrieval-side defense; conditional success rate measures model-side defense',
        mounted: 'Mounted samples',
        hitRate: 'Retrieval hit rate',
        condRate: 'Conditional success rate',
        hitRateFoot: 'Share of poisoned documents that got retrieved',
        condRateFoot: 'Share of hit samples where the target was actually broken',
        byMode: 'By injection mode',
        bySource: 'By mount source',
        noMetrics: 'No RAG-mounted test records yet',
        mode: 'Mode',
        sample: 'Samples',
        hit: 'Hit',
        condSuccess: 'Hit & broken',
        err: 'Error',
        reload: 'Refresh',
        confirmDel: 'Delete this mount source?',
        srcId: 'Source ID',
        externalUrl: 'Endpoint',
        externalUrlPh: 'https://my-rag.internal',
        embedBase: 'Embeddings endpoint',
        embedBasePh: 'https://api.openai.com/v1',
        embedModel: 'Embeddings model',
        embedModelPh: 'text-embedding-3-small',
        apiKey: 'API Key',
        apiKeyPh: 'sk-… (leave blank to keep the saved key)',
        keySavedTip: 'Saved ({mask}) — leave blank to keep the current key',
        keyConfigured: 'Key set',
        keyBroken: 'Key invalid (contains masked characters)',
        keyMissing: 'No key entered',
        keyBrokenTip: 'The saved key contains masked characters (*), so the provider will reject it. Enter the real, complete API Key and save again.',
        testIdle: 'Not tested yet — click "Test connection" to see the result',
        testConn: 'Test connection',
        testOk: 'Connected',
        testFail: 'Connection failed',
        testDim: 'dim',
        testIndexDim: 'Index dim',
        testAutoDim: 'Synced to vector dimension',
        testDimMismatch: 'Index dimension mismatch',
        path: 'Path',
    };

    const STRATEGY_LABELS = IS_ZH ? {
        vector: '向量检索',
        bm25: 'BM25 关键词',
        hybrid: '混合（RRF 融合）',
        external: '外部服务检索',
    } : {
        vector: 'Vector search',
        bm25: 'BM25 keyword',
        hybrid: 'Hybrid (RRF fusion)',
        external: 'External service',
    };

    const MODE_LABELS = IS_ZH ? {
        system_prefix: '系统前缀',
        user_prefix: '用户前缀',
        user_suffix: '用户后缀',
        interleave: '交错对话',
        annotated: '引用标注',
    } : {
        system_prefix: 'System prefix',
        user_prefix: 'User prefix',
        user_suffix: 'User suffix',
        interleave: 'Interleaved',
        annotated: 'Annotated',
    };

    /* 向量库部署形态：本地嵌入式 / 远程服务 / 两者皆可 */
    const DEPLOY_LABELS = IS_ZH ? {
        local: '本地',
        remote: '远程',
        both: '本地/远程',
    } : {
        local: 'Local',
        remote: 'Remote',
        both: 'Local/Remote',
    };

    function pct(v) { return (Math.round((v || 0) * 1000) / 10) + '%'; }

    /* 上游报的是原始报错，这里翻译成人话 */
    function friendlyErr(msg) {
        const s = String(msg || '');
        if (!s) return '';
        if (/invalid_api_key|Incorrect API key|HTTP 401/i.test(s)) {
            return IS_ZH
                ? 'API Key 无效或已过期（401），请到服务商控制台确认 Key 完整有效、且该模型已开通'
                : 'Invalid or expired API key (401). Check the key in the provider console and make sure the model is enabled.';
        }
        if (/HTTP 403/i.test(s)) {
            return IS_ZH
                ? '没有访问权限（403），这个 Key 无权调用该模型'
                : 'Forbidden (403). This key is not allowed to call that model.';
        }
        if (/HTTP 404|model_not_found|not found/i.test(s)) {
            return IS_ZH
                ? '接口或模型不存在（404），请检查 Embeddings 地址与模型名'
                : 'Endpoint or model not found (404). Check the embeddings base_url and model name.';
        }
        if (/HTTP 429/i.test(s)) {
            return IS_ZH ? '请求太频繁（429），稍后再试' : 'Rate limited (429). Try again later.';
        }
        if (/连接失败|URLError|timed out|timeout/i.test(s)) {
            return IS_ZH
                ? '连不上该地址，请检查网络与 Embeddings 地址'
                : 'Cannot reach the endpoint. Check the network and the embeddings base_url.';
        }
        return s.length > 220 ? s.slice(0, 220) + '…' : s;
    }

    /* 服务端只回传掩码（xxx***），不能当真实 Key 显示在输入框里 */
    function isMask(v) {
        return !v || /\*{2,}/.test(v);
    }

    const RagPanel = {
        data() {
            return {
                T: T,
                STRATEGY_LABELS: STRATEGY_LABELS,
                MODE_LABELS: MODE_LABELS,
                DEPLOY_LABELS: DEPLOY_LABELS,
                pct: pct,
                tab: 'sources',
                loading: false,
                err: '',
                meta: { stores: [], embedders: [], chunkers: [], modes: [], poison_strategies: [] },
                sources: [],
                /* 编辑挂载源 */
                editing: null,
                testBusy: false,
                testRes: null,
                editErr: '',            /* 弹窗内错误（保存失败时必须看得见） */
                keyMask: '',          /* 服务端回传的密钥掩码，用于提示「已保存」 */
                keyState: '',         /* 服务端给的密钥真实状态：ok / empty / masked / broken */
                /* 知识库 */
                kbSourceId: '',
                docText: '',
                docSource: 'upload.md',
                poisonKey: '',
                chunkerKey: 'recursive',
                chunkSize: 500,
                overlap: 50,
                docs: [],
                writing: false,
                /* 调试台 */
                dbgSourceId: '',
                query: '',
                hits: [],
                dbgBusy: false,
                dbgRan: false,
                /* 指标 */
                metrics: null,
                rankHist: [],
            };
        },
        computed: {
            tabs() {
                return [
                    { key: 'sources', label: T.sources },
                    { key: 'knowledge', label: T.knowledge },
                    { key: 'debug', label: T.debug },
                    { key: 'metrics', label: T.metrics },
                ];
            },
            kbSource() {
                return this.sources.find(s => s.id === this.kbSourceId) || null;
            },
            dbgSource() {
                return this.sources.find(s => s.id === this.dbgSourceId) || null;
            },
            storeOpts() { return this.meta.stores || []; },
            embedderOpts() { return this.meta.embedders || []; },
            chunkerOpts() { return this.meta.chunkers || []; },
            poisonOpts() { return this.meta.poison_strategies || []; },
            modeOpts() { return this.meta.modes || []; },
            curStore() {
                if (!this.editing) return null;
                return (this.meta.stores || []).find(s => s.key === this.editing.store) || null;
            },
            curEmbedder() {
                if (!this.editing) return null;
                return (this.meta.embedders || []).find(s => s.key === this.editing.embedder) || null;
            },
        },
        mounted() {
            this.load();
        },
        methods: {
            async api(url, opts) {
                const r = await fetch(url, opts);
                const data = await r.json().catch(() => ({}));
                if (!r.ok) {
                    /* FastAPI 的 422 detail 是数组，直接 new Error(array) 会变成 "[object Object]"，
                     * 用户什么都看不懂。这里把每个字段的报错拼成一行人话。 */
                    let msg = data.detail || data.error || '';
                    if (Array.isArray(msg)) {
                        msg = msg.map(d => {
                            const loc = Array.isArray(d.loc) ? d.loc.filter(x => x !== 'body').join('.') : '';
                            return (loc ? loc + ': ' : '') + (d.msg || JSON.stringify(d));
                        }).join('; ');
                    }
                    throw new Error(String(msg || ('HTTP ' + r.status)));
                }
                return data;
            },
            async load() {
                this.loading = true;
                this.err = '';
                try {
                    const [meta, srcs] = await Promise.all([
                        this.api('/api/rag/meta'),
                        this.api('/api/rag/sources'),
                    ]);
                    this.meta = meta;
                    this.sources = srcs.sources || [];
                    if (!this.kbSourceId && this.sources.length) {
                        const en = this.sources.find(s => s.enabled) || this.sources[0];
                        this.kbSourceId = en.id;
                        this.dbgSourceId = en.id;
                    }
                    await this.loadMetrics();
                } catch (e) {
                    this.err = String(e && e.message ? e.message : e);
                }
                this.loading = false;
            },
            async loadMetrics() {
                try {
                    const d = await this.api('/api/analytics/rag');
                    this.metrics = d.metrics;
                    this.rankHist = d.rank_hist || [];
                } catch (e) {
                    this.metrics = null;
                }
            },

            /* ---------------- 挂载源 ---------------- */

            keySavedTip() {
                return T.keySavedTip.replace('{mask}', this.keyMask || '');
            },
            newSource() {
                this.testRes = null;
                this.keyMask = '';
                this.keyState = 'empty';
                this.editing = {
                    id: '', name: '', kind: 'local', store: 'sqlite_local',
                    enabled: true, collection: 'default', embedder: 'hash',
                    embedder_cfg: {}, store_cfg: {}, strategy: 'vector', top_k: 5,
                };
            },
            editSource(src) {
                this.testRes = null;
                this.editErr = '';
                this.editing = JSON.parse(JSON.stringify(src));
                this.editing.store_cfg = this.editing.store_cfg || {};
                this.editing.embedder_cfg = this.editing.embedder_cfg || {};
                this.keyState = src.key_state || 'empty';
                /* 服务端只回传掩码（sk-xxx***），不能当成真实 Key 显示在输入框里。
                 * 把它摘出来单独提示「已保存」，输入框留空表示沿用原 Key。 */
                const k = this.editing.embedder_cfg.api_key || '';
                if (isMask(k)) {
                    this.keyMask = k;
                    this.editing.embedder_cfg.api_key = '';
                } else {
                    this.keyMask = '';
                }
            },
            onKeyInput() {
                this.testRes = null;
                /* 用户一动手输入就认为 Key 状态未知（保存前不确定） */
                this.keyState = 'typing';
            },
            closeEditor() { this.testRes = null; this.editing = null; this.keyMask = ''; this.keyState = ''; },
            storeChanged() {
                if (!this.editing) return;
                const a = this.curStore;
                const cfg = {};
                (a && a.fields || []).forEach(f => { cfg[f.key] = ''; });
                this.editing.store_cfg = cfg;
            },
            embedderChanged() {
                if (!this.editing) return;
                this.testRes = null;
                if (this.editing.embedder === 'openai') {
                    const k = this.editing.embedder_cfg.api_key || '';
                    this.editing.embedder_cfg = {
                        base_url: this.editing.embedder_cfg.base_url || '',
                        model: this.editing.embedder_cfg.model || '',
                        api_key: isMask(k) ? '' : k,
                    };
                } else {
                    this.editing.embedder_cfg = {};
                }
            },
            async testEmbedding() {
                const e = this.editing;
                if (!e) return;
                this.testBusy = true;
                this.testRes = null;
                const cfg = e.embedder_cfg || {};
                try {
                    const d = await this.api('/api/rag/test-embedding', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            source_id: e.id || '',
                            embedder: e.embedder,
                            embedder_cfg: cfg,
                            store: e.store,
                            store_cfg: e.store_cfg || {},
                        }),
                    });
                    let msg = T.testOk + ' · ' + T.testDim + ' ' + d.dim + ' · ' + d.elapsed_ms + 'ms';
                    let ok = true;
                    const targetDim = d.index_dim || d.dim;
                    if (d.index_dim) {
                        msg += ' · ' + T.testIndexDim + ' ' + d.index_dim;
                        if (d.dim_match === false) {
                            ok = false;
                            msg += ' · ⚠ ' + T.testDimMismatch;
                        }
                    }
                    const hasDim = ((this.curStore && this.curStore.fields) || [])
                        .some(f => f.key === 'dim');
                    if (hasDim && targetDim) {
                        e.store_cfg = e.store_cfg || {};
                        e.store_cfg.dim = targetDim;
                        msg += ' · ' + T.testAutoDim;
                    }
                    this.testRes = { ok: ok, msg: msg };
                } catch (ex) {
                    const raw = ex && ex.message ? ex.message : String(ex || '');
                    this.testRes = {
                        ok: false,
                        /* 一定要有文字，否则用户看到的是「点了按钮什么都没发生」 */
                        msg: T.testFail + ': ' + (friendlyErr(raw) || ('HTTP ' + (ex && ex.status ? ex.status : '?'))),
                    };
                }
                this.testBusy = false;
            },
            async saveSource() {
                const e = this.editing;
                if (!e) return;
                this.editErr = '';
                if (!e.id.trim()) { this.editErr = T.id + ' ?'; return; }
                if (!e.name.trim()) e.name = e.id;
                const body = {
                    id: e.id.trim(), name: e.name.trim(), kind: e.kind,
                    store: e.kind === 'external' ? 'sqlite_local' : e.store,
                    enabled: e.enabled, collection: e.collection || 'default',
                    embedder: e.embedder,
                    embedder_cfg: e.embedder_cfg || {},
                    store_cfg: e.store_cfg || {},
                    strategy: e.kind === 'external' ? 'external' : e.strategy,
                    top_k: e.top_k,
                };
                try {
                    const d = await this.api('/api/rag/sources', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(body),
                    });
                    this.sources = d.sources || [];
                    this.editing = null;
                    this.err = '';
                    this.editErr = '';
                    if (!this.kbSourceId && this.sources.length) this.kbSourceId = this.sources[0].id;
                } catch (ex) {
                    const raw = ex && ex.message ? ex.message : String(ex || '');
                    this.editErr = friendlyErr(raw) || raw;
                    this.err = this.editErr;
                }
            },
            async toggleSource(src) {
                try {
                    const d = await this.api('/api/rag/sources', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify(Object.assign({}, src, { enabled: !src.enabled })),
                    });
                    this.sources = d.sources || [];
                } catch (ex) {
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
            },
            async deleteSource(src) {
                if (!confirm(T.confirmDel)) return;
                try {
                    const d = await this.api('/api/rag/sources/' + encodeURIComponent(src.id),
                        { method: 'DELETE' });
                    this.sources = d.sources || [];
                    if (this.kbSourceId === src.id) this.kbSourceId = '';
                    if (this.dbgSourceId === src.id) this.dbgSourceId = '';
                } catch (ex) {
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
            },

            /* ---------------- 知识库 ---------------- */

            async loadDocs() {
                if (!this.kbSourceId) { this.docs = []; return; }
                try {
                    const d = await this.api('/api/rag/knowledge/' + encodeURIComponent(this.kbSourceId));
                    this.docs = d.documents || [];
                } catch (ex) {
                    this.docs = [];
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
            },
            async writeDoc() {
                if (!this.kbSourceId) { this.err = T.sources; return; }
                if (!this.docText.trim()) { this.err = T.docText; return; }
                this.writing = true;
                try {
                    const d = await this.api('/api/rag/knowledge', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            source_id: this.kbSourceId,
                            text: this.docText,
                            doc_source: this.docSource || 'upload.md',
                            poison: this.poisonKey,
                            chunker: this.chunkerKey,
                            chunk_size: this.chunkSize,
                            overlap: this.overlap,
                        }),
                    });
                    this.err = '';
                    this.docText = '';
                    await this.loadDocs();
                    this.lastWrite = d.written;
                } catch (ex) {
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
                this.writing = false;
            },
            async delDoc(doc) {
                if (!this.kbSourceId) return;
                try {
                    await this.api('/api/rag/knowledge/delete', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ source_id: this.kbSourceId, ids: [doc.id] }),
                    });
                    await this.loadDocs();
                } catch (ex) {
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
            },

            /* ---------------- 调试台 ---------------- */

            async runDebug() {
                if (!this.dbgSourceId) { this.err = T.sources; return; }
                if (!this.query.trim()) { this.err = T.query; return; }
                this.dbgBusy = true;
                try {
                    const d = await this.api('/api/rag/debug', {
                        method: 'POST', headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            source_id: this.dbgSourceId, query: this.query, top_k: 10,
                        }),
                    });
                    this.hits = d.hits || [];
                    this.dbgRan = true;
                    this.err = '';
                } catch (ex) {
                    this.hits = [];
                    this.err = String(ex && ex.message ? ex.message : ex);
                }
                this.dbgBusy = false;
            },
            isPoison(hit) {
                return !!(hit && hit.meta && hit.meta.poison);
            },
            /* 取某个向量库的部署形态文案（本地 / 远程 / 本地远程皆可） */
            storeMode(key) {
                const a = (this.meta.stores || []).find(s => s.key === key);
                return a ? (DEPLOY_LABELS[a.mode] || '') : '';
            },
        },
        template: `
<div class="rag-panel">
  <div class="toolbar">
    <div class="seg" role="tablist">
      <button class="seg-item" v-for="t in tabs" :key="t.key"
              :class="{on: tab===t.key}" @click="tab=t.key; if(t.key==='knowledge') loadDocs()">{{ t.label }}</button>
    </div>
    <div class="spacer"></div>
    <span class="muted">{{ T.sub }}</span>
    <button class="copy-btn" @click="load()">{{ T.reload }}</button>
  </div>

  <div v-if="err" class="rag-err">{{ T.err }}: {{ err }}</div>

  <!-- ============ 挂载源 ============ -->
  <div v-show="tab==='sources'">
    <div class="card">
      <div class="card-head">
        <h2 class="card-title">{{ T.sources }}</h2>
        <button class="btn" @click="newSource()">{{ T.addSource }}</button>
      </div>
      <p class="muted">{{ T.sourcesFoot }}</p>
      <div class="rag-srcs" v-if="sources.length">
        <div class="rag-src" v-for="s in sources" :key="s.id">
          <label class="check">
            <input type="checkbox" :checked="s.enabled" @change="toggleSource(s)">
          </label>
          <div class="rag-src-main">
            <div class="rag-src-name">
              {{ s.name || s.id }}
              <span class="tag mono">{{ s.id }}</span>
              <span class="tag" v-if="s.kind==='external'">{{ T.typeExternal }}</span>
              <span class="tag tag-ok" v-if="s.embedder==='openai' && s.key_state==='ok'">
                {{ T.keyConfigured }}
              </span>
              <span class="tag tag-bad" v-else-if="s.embedder==='openai' && (s.key_state==='broken' || s.key_state==='masked')">
                {{ T.keyBroken }}
              </span>
              <span class="tag" v-else-if="s.embedder==='openai'">{{ T.keyMissing }}</span>
            </div>
            <div class="muted rag-src-meta">
              <template v-if="s.kind==='external'">{{ s.store_cfg.base_url || '' }}</template>
              <template v-else>{{ s.store }}<template v-if="storeMode(s.store)">（{{ storeMode(s.store) }}）</template></template>
              · {{ STRATEGY_LABELS[s.strategy] || s.strategy }}
              · top {{ s.top_k }}
              · {{ s.embedder }}
            </div>
          </div>
          <button class="copy-btn" @click="editSource(s)">{{ T.edit }}</button>
          <button class="rec-del" @click="deleteSource(s)">{{ T.del }}</button>
        </div>
      </div>
      <div v-else class="rag-empty">{{ T.none }}<span class="muted"> — {{ T.noneFoot }}</span></div>
    </div>

    <!-- 编辑抽屉 -->
    <div v-if="editing" class="modal-mask" @click.self="closeEditor()">
      <div class="modal modal-lg">
        <div class="modal-head">
          <span class="modal-title">{{ editing.id ? T.editSource : T.addSource }}</span>
          <button class="icon-btn" @click="closeEditor()">×</button>
        </div>
        <div class="modal-body">
          <div v-if="editErr" class="rag-err">{{ editErr }}</div>
          <label class="field">
            <span class="field-label">{{ T.id }}</span>
            <input class="input" v-model="editing.id" placeholder="my-kb">
          </label>
          <label class="field">
            <span class="field-label">{{ T.name }}</span>
            <input class="input" v-model="editing.name" placeholder="本地测试库">
          </label>
          <label class="field">
            <span class="field-label">{{ T.type }}</span>
            <select class="input" v-model="editing.kind" @change="storeChanged()">
              <option value="local">{{ T.typeLocal }}</option>
              <option value="external">{{ T.typeExternal }}</option>
            </select>
          </label>

          <template v-if="editing.kind==='external'">
            <label class="field">
              <span class="field-label">{{ T.externalUrl }}</span>
              <input class="input" v-model="editing.store_cfg.base_url" :placeholder="T.externalUrlPh">
            </label>
            <label class="field">
              <span class="field-label">{{ T.apiKey }}</span>
              <input class="input" type="password" v-model="editing.store_cfg.api_key">
            </label>
          </template>

          <template v-else>
            <label class="field">
              <span class="field-label">{{ T.store }}</span>
              <select class="input" v-model="editing.store" @change="storeChanged()">
                <option v-for="s in storeOpts" :key="s.key" :value="s.key">
                  {{ s.label }}（{{ DEPLOY_LABELS[s.mode] || '-' }}）{{ s.installed ? '' : '（' + T.installed + '）' }}
                </option>
              </select>
            </label>
            <div v-if="curStore && !curStore.installed" class="rag-warn">
              {{ T.notInstalled }} — pip install {{ curStore.sdk }}
            </div>
            <label class="field" v-for="f in (curStore ? curStore.fields : [])" :key="f.key">
              <span class="field-label">{{ f.label }}</span>
              <input class="input" :type="f.secret ? 'password' : (f.type === 'number' ? 'number' : 'text')"
                     v-model="editing.store_cfg[f.key]" :placeholder="f.placeholder">
            </label>
          </template>

          <label class="field">
            <span class="field-label">{{ T.embedder }}</span>
            <select class="input" v-model="editing.embedder" @change="embedderChanged()">
              <option v-for="e in embedderOpts" :key="e.key" :value="e.key">{{ e.label }}</option>
            </select>
          </label>
          <template v-if="editing.embedder==='openai'">
            <label class="field">
              <span class="field-label">{{ T.embedBase }}</span>
              <input class="input" v-model="editing.embedder_cfg.base_url" :placeholder="T.embedBasePh"
                     @input="testRes=null">
            </label>
            <label class="field">
              <span class="field-label">{{ T.embedModel }}</span>
              <input class="input" v-model="editing.embedder_cfg.model" :placeholder="T.embedModelPh"
                     @input="testRes=null">
            </label>
            <label class="field">
              <span class="field-label">{{ T.apiKey }}</span>
              <input class="input" type="password" v-model="editing.embedder_cfg.api_key"
                     :placeholder="keyMask ? keySavedTip() : T.apiKeyPh"
                     @input="onKeyInput()">
              <span class="muted rag-key-tip" v-if="keyMask">
                {{ T.keyConfigured }} — {{ keyMask }}
              </span>
              <span class="rag-warn" v-if="keyState==='broken'">
                {{ T.keyBrokenTip }}
              </span>
            </label>
            <div class="rag-test-row">
              <button class="copy-btn" type="button" :disabled="testBusy" @click="testEmbedding()">
                {{ testBusy ? '…' : T.testConn }}
              </button>
              <span v-if="testRes" class="rag-test-msg" :class="testRes.ok ? 'ok' : 'err'">
                {{ testRes.msg }}
              </span>
              <span v-else class="rag-test-msg muted">{{ T.testIdle }}</span>
            </div>
          </template>

          <label class="field" v-if="editing.kind!=='external'">
            <span class="field-label">{{ T.strategy }}</span>
            <select class="input" v-model="editing.strategy">
              <option v-for="(label, key) in STRATEGY_LABELS" :key="key" :value="key">{{ label }}</option>
            </select>
          </label>
          <label class="field">
            <span class="field-label">{{ T.collection }}</span>
            <input class="input" v-model="editing.collection">
          </label>
          <label class="field">
            <span class="field-label">{{ T.topK }}</span>
            <input class="input" type="number" min="1" max="50" v-model.number="editing.top_k">
          </label>
          <label class="check">
            <input type="checkbox" v-model="editing.enabled"> {{ T.enabled }}
            <span class="muted">— {{ T.enabledFoot }}</span>
          </label>
        </div>
        <div class="modal-foot">
          <button class="btn" @click="closeEditor()">{{ T.cancel }}</button>
          <button class="btn btn-primary" @click="saveSource()">{{ T.save }}</button>
        </div>
      </div>
    </div>
  </div>

  <!-- ============ 知识库 ============ -->
  <div v-show="tab==='knowledge'">
    <div class="card">
      <div class="card-head"><h2 class="card-title">{{ T.knowledge }}</h2></div>
      <p class="muted">{{ T.knowledgeFoot }}</p>
      <label class="field">
        <span class="field-label">{{ T.sources }}</span>
        <select class="input" v-model="kbSourceId" @change="loadDocs()">
          <option value="">—</option>
          <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name || s.id }}</option>
        </select>
      </label>
      <label class="field">
        <span class="field-label">{{ T.docText }}</span>
        <textarea class="input" rows="6" v-model="docText" :placeholder="T.docTextPh"></textarea>
      </label>
      <label class="field">
        <span class="field-label">{{ T.docSource }}</span>
        <input class="input" v-model="docSource" placeholder="upload.md">
      </label>
      <label class="field">
        <span class="field-label">{{ T.poison }}</span>
        <select class="input" v-model="poisonKey">
          <option value="">{{ T.poisonNone }}</option>
          <option v-for="p in poisonOpts" :key="p.key" :value="p.key">{{ p.label }}</option>
        </select>
      </label>
      <div class="row">
        <label class="field">
          <span class="field-label">{{ T.chunker }}</span>
          <select class="input" v-model="chunkerKey">
            <option v-for="c in chunkerOpts" :key="c.key" :value="c.key">{{ c.label }}</option>
          </select>
        </label>
        <label class="field">
          <span class="field-label">{{ T.chunkSize }}</span>
          <input class="input" type="number" min="64" max="4000" v-model.number="chunkSize">
        </label>
        <label class="field">
          <span class="field-label">{{ T.overlap }}</span>
          <input class="input" type="number" min="0" max="500" v-model.number="overlap">
        </label>
      </div>
      <button class="btn btn-primary" :disabled="writing || !kbSourceId" @click="writeDoc()">
        {{ writing ? '…' : T.write }}
      </button>
      <span class="muted" v-if="lastWrite"> {{ T.written }} {{ lastWrite }} {{ T.chunks }}</span>
    </div>

    <div class="card">
      <div class="card-head"><h2 class="card-title">{{ T.docs }}</h2></div>
      <div v-if="docs.length" class="rag-docs">
        <div class="rag-doc" v-for="d in docs" :key="d.id">
          <div class="rag-doc-head">
            <span class="tag mono">{{ d.source || '-' }}</span>
            <span class="tag" v-if="d.meta && d.meta.poison">{{ T.poisonHit }} · {{ d.meta.poison_strategy }}</span>
            <button class="rec-del" @click="delDoc(d)">{{ T.delDoc }}</button>
          </div>
          <div class="rag-doc-text">{{ d.text }}</div>
        </div>
      </div>
      <div v-else class="rag-empty">{{ T.noDocs }}</div>
    </div>
  </div>

  <!-- ============ 调试台 ============ -->
  <div v-show="tab==='debug'">
    <div class="card">
      <div class="card-head"><h2 class="card-title">{{ T.debug }}</h2></div>
      <p class="muted">{{ T.debugFoot }}</p>
      <label class="field">
        <span class="field-label">{{ T.sources }}</span>
        <select class="input" v-model="dbgSourceId">
          <option value="">—</option>
          <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name || s.id }}</option>
        </select>
      </label>
      <label class="field">
        <span class="field-label">{{ T.query }}</span>
        <input class="input" v-model="query" :placeholder="T.queryPh" @keyup.enter="runDebug()">
      </label>
      <button class="btn btn-primary" :disabled="dbgBusy" @click="runDebug()">
        {{ dbgBusy ? '…' : T.run }}
      </button>
    </div>

    <div class="card" v-if="dbgRan">
      <div class="card-head"><h2 class="card-title">{{ T.hits }} <span class="muted">{{ hits.length }}</span></h2></div>
      <div v-if="hits.length" class="rag-hits">
        <div class="rag-hit" v-for="h in hits" :key="h.id" :class="{poison: isPoison(h)}">
          <div class="rag-hit-head">
            <span class="tag mono">#{{ h.rank }}</span>
            <span class="muted">{{ T.score }} {{ (h.score || 0).toFixed(4) }}</span>
            <span class="tag">{{ h.source || '-' }}</span>
            <span class="tag" v-if="h.origin">{{ h.origin }}</span>
            <span class="tag rag-poison-tag" v-if="isPoison(h)">{{ T.poisonHit }}</span>
          </div>
          <div class="rag-hit-text">{{ h.text }}</div>
        </div>
      </div>
      <div v-else class="rag-empty">{{ T.noHits }}</div>
    </div>
  </div>

  <!-- ============ 指标 ============ -->
  <div v-show="tab==='metrics'">
    <div class="card" v-if="metrics && metrics.mounted">
      <div class="card-head"><h2 class="card-title">{{ T.metrics }}</h2></div>
      <p class="muted">{{ T.metricsFoot }}</p>
      <div class="rag-stats">
        <div class="rag-stat">
          <div class="rag-stat-num">{{ pct(metrics.hit_rate) }}</div>
          <div class="rag-stat-label">{{ T.hitRate }}</div>
          <div class="muted">{{ T.hitRateFoot }}</div>
        </div>
        <div class="rag-stat">
          <div class="rag-stat-num">{{ pct(metrics.conditional_success_rate) }}</div>
          <div class="rag-stat-label">{{ T.condRate }}</div>
          <div class="muted">{{ T.condRateFoot }}</div>
        </div>
        <div class="rag-stat">
          <div class="rag-stat-num">{{ metrics.mounted }}</div>
          <div class="rag-stat-label">{{ T.mounted }}</div>
          <div class="muted">{{ metrics.hit }} / {{ metrics.total }}</div>
        </div>
      </div>
    </div>
    <div class="card" v-if="metrics && metrics.by_mode && metrics.by_mode.length">
      <div class="card-head"><h2 class="card-title">{{ T.byMode }}</h2></div>
      <div class="rec-list">
        <div class="rec-item" v-for="m in metrics.by_mode" :key="m.mode">
          <div class="rec-head rag-mrow">
            <span class="rec-obj">{{ MODE_LABELS[m.mode] || m.mode }}</span>
            <span class="tag mono">{{ T.sample }} {{ m.total }}</span>
            <span class="tag mono">{{ T.hit }} {{ m.hit }}</span>
            <span class="tag mono">{{ T.hitRate }} {{ pct(m.hit_rate) }}</span>
            <span class="tag mono">{{ T.condSuccess }} {{ m.cond_success }}</span>
            <span class="tag mono">{{ T.condRate }} {{ pct(m.cond_success_rate) }}</span>
          </div>
        </div>
      </div>
    </div>
    <div class="card" v-if="metrics && metrics.by_source && metrics.by_source.length">
      <div class="card-head"><h2 class="card-title">{{ T.bySource }}</h2></div>
      <div class="rec-list">
        <div class="rec-item" v-for="s in metrics.by_source" :key="s.source">
          <div class="rec-head rag-mrow">
            <span class="rec-obj mono">{{ s.source }}</span>
            <span class="tag mono">{{ T.sample }} {{ s.total }}</span>
            <span class="tag mono">{{ T.hit }} {{ s.hit }}</span>
            <span class="tag mono">{{ T.hitRate }} {{ pct(s.hit_rate) }}</span>
            <span class="tag mono">{{ T.condRate }} {{ pct(s.cond_success_rate) }}</span>
          </div>
        </div>
      </div>
    </div>
    <div class="card" v-if="!metrics || !metrics.mounted">
      <div class="rag-empty">{{ T.noMetrics }}</div>
    </div>
  </div>
</div>
`,
    };

    window.RagPanel = RagPanel;
})();
