import { useEffect, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  ChevronLeft,
  FilePlus2,
  FolderOpen,
  Loader2,
  LogOut,
  Plus,
  Stethoscope,
  Upload,
  X,
} from 'lucide-react';

import { api, errorMessage } from '../api';
import { formatTime, platformLabel, scopeLabel } from '../labels';
import type {
  CaseCreateRequest,
  CaseSummary,
  DemoTemplate,
  DemoTemplateMessage,
  UserView,
} from '../types';

interface CaseLibraryProps {
  user: UserView;
  onOpenCase: (caseId: string) => void;
  onLogout: () => void;
}

export function CaseLibrary({ user, onOpenCase, onLogout }: CaseLibraryProps) {
  const [templates, setTemplates] = useState<DemoTemplate[]>([]);
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [creating, setCreating] = useState<string | null>(null);
  const [createError, setCreateError] = useState('');
  const [newOpen, setNewOpen] = useState(false);
  const [newStep, setNewStep] = useState<1 | 2>(1);
  const [formTitle, setFormTitle] = useState('');
  const [formQuestion, setFormQuestion] = useState('');
  const [formDepartment, setFormDepartment] = useState('');
  const [formMaterials, setFormMaterials] = useState('');
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState('');

  async function refresh() {
    setLoading(true);
    setError('');
    try {
      const [templateItems, caseItems] = await Promise.all([
        api.listDemoTemplates(),
        api.listCases(),
      ]);
      setTemplates(templateItems);
      setCases(caseItems);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
  }, []);

  async function createCase(templateKey: string) {
    setCreating(templateKey);
    setCreateError('');
    try {
      const created = await api.createDemoCase(templateKey);
      onOpenCase(created.id);
    } catch (err) {
      setCreateError(errorMessage(err));
    } finally {
      setCreating(null);
    }
  }

  function resetNewForm() {
    setNewStep(1);
    setFormTitle('');
    setFormQuestion('');
    setFormDepartment('');
    setFormMaterials('');
    setFormError('');
    setFormLoading(false);
  }

  function openNewForm() {
    resetNewForm();
    setNewOpen(true);
  }

  function closeNewForm() {
    setNewOpen(false);
    resetNewForm();
  }

  function materialLine(message: DemoTemplateMessage): string {
    const meta = [
      message.speaker_name || '医生',
      message.source_id ? `来源ID ${message.source_id}` : '',
      message.created_at ? `时间 ${message.created_at}` : '',
      message.source_nature ? `性质 ${message.source_nature}` : '',
      message.original_author && message.original_author !== message.speaker_name
        ? `原作者 ${message.original_author}`
        : '',
    ].filter(Boolean);
    return `医生｜${meta.join('｜')}：${message.text}`;
  }

  async function importTemplate(templateKey: string) {
    setFormLoading(true);
    setFormError('');
    try {
      const detail = await api.getDemoTemplate(templateKey);
      setFormQuestion(detail.patient_question || formQuestion);
      setFormTitle(detail.title);
      setFormDepartment(detail.department || '');
      setFormMaterials(
        detail.messages
          .filter((message) => message.role === 'doctor')
          .map(materialLine)
          .join('\n\n'),
      );
      setNewStep(2);
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setFormLoading(false);
    }
  }

  function parseMaterials(text: string): CaseCreateRequest['materials'] {
    const trimmed = text.trim();
    if (!trimmed) return [];
    const blocks = trimmed.split(/\n\s*\n/).map((block) => block.trim()).filter(Boolean);
    return blocks.map((block) => {
      const match = block.match(
        /^(医生|患者|家属)(?:｜([^：\n]*))?：([\s\S]*)$/,
      );
      if (!match) {
        return { role: 'doctor', content: block };
      }
      const [, roleLabel, metaRaw, content] = match;
      const meta = (metaRaw || '').split('｜').map((item) => item.trim()).filter(Boolean);
      let speakerName: string | null = null;
      let sourceId: string | null = null;
      let sourceTime: string | null = null;
      let sourceNature: string | null = null;
      let originalAuthor: string | null = null;
      meta.forEach((item) => {
        if (item.startsWith('来源ID ')) sourceId = item.slice(4).trim();
        else if (item.startsWith('时间 ')) sourceTime = item.slice(3).trim();
        else if (item.startsWith('性质 ')) sourceNature = item.slice(3).trim();
        else if (item.startsWith('原作者 ')) originalAuthor = item.slice(4).trim();
        else if (!speakerName) speakerName = item;
      });
      return {
        role: roleLabel === '医生' ? 'doctor' : 'patient',
        source_id: sourceId,
        speaker_name: speakerName,
        content: content.trim(),
        source_time: sourceTime,
        source_nature: sourceNature,
        original_author: originalAuthor,
      };
    });
  }

  async function createFromForm() {
    if (!formQuestion.trim()) {
      setFormError('请先填写患者或家属本次的咨询问题。');
      setNewStep(1);
      return;
    }
    setFormLoading(true);
    setFormError('');
    try {
      const payload: CaseCreateRequest = {
        title: formTitle.trim() || null,
        patient_question: formQuestion.trim(),
        department: formDepartment.trim() || null,
        materials: parseMaterials(formMaterials),
      };
      const created = await api.createCase(payload);
      closeNewForm();
      onOpenCase(created.id);
    } catch (err) {
      setFormError(errorMessage(err));
    } finally {
      setFormLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand">
            <Stethoscope size={19} />
            医知协同
            <span>MediPeer</span>
          </div>
        </div>
        <div className="topbar-right">
          <span className="user-chip">
            {user.display_name || user.username} · {user.role}
          </span>
          <button className="btn btn-ghost btn-sm" onClick={onLogout}>
            <LogOut size={14} />
            退出
          </button>
        </div>
      </header>

      <main className="library-main">
        <div className="page-head">
          <h1>案例库</h1>
        </div>

        <section className="panel panel-new-consultation">
          <div className="panel-head">
            <h2>新建咨询</h2>
          </div>
          <div className="new-consult-row">
            <button className="btn btn-primary" onClick={openNewForm}>
              <FilePlus2 size={15} />
              新建咨询
            </button>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>演示模板</h2>
          </div>
          <div className="template-grid">
            {templates.map((template) => (
              <article className="template-item" key={template.key}>
                <div className="template-meta-row">
                  <span className="badge badge-platform">
                    {platformLabel(template.platform)}
                  </span>
                  <span className="badge badge-scope">
                    {scopeLabel(template.validation_scope)}
                  </span>
                </div>
                <h3>{template.title}</h3>
                <p>{template.department || '科室未标注'}</p>
                <div className="template-actions">
                  <button
                    className="btn btn-sm"
                    disabled={formLoading}
                    onClick={() => {
                      openNewForm();
                      void importTemplate(template.key);
                    }}
                  >
                    <Upload size={14} />
                    导入材料
                  </button>
                  <button
                    className="btn btn-primary btn-sm"
                    disabled={creating === template.key}
                    onClick={() => void createCase(template.key)}
                  >
                    {creating === template.key ? (
                      <Loader2 className="spin" size={14} />
                    ) : (
                      <Plus size={14} />
                    )}
                    {creating === template.key ? '正在复制' : '复制到我的案例'}
                  </button>
                </div>
              </article>
            ))}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>当前会话案例</h2>
          </div>
          {loading ? (
            <div className="empty-state">
              <Loader2 className="spin" size={20} />
              正在加载案例列表…
            </div>
          ) : error ? (
            <div className="empty-state error-block">
              <AlertCircle size={20} />
              {error}
              <button className="btn btn-sm" onClick={() => void refresh()}>
                重新加载
              </button>
            </div>
          ) : cases.length === 0 ? (
            <div className="empty-state">
              <FolderOpen size={22} />
              还没有案例
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>案例</th>
                    <th>科室</th>
                    <th>来源</th>
                    <th>验证范围</th>
                    <th>版本</th>
                    <th>更新时间</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {cases.map((item) => (
                    <tr key={item.id}>
                      <td>
                        <div className="case-title-cell">
                          <span className="case-id">{item.id.slice(0, 8)}</span>
                          <span>{item.title}</span>
                        </div>
                      </td>
                      <td>{item.department || '—'}</td>
                      <td>{platformLabel(item.platform)}</td>
                      <td>
                        <span className="badge badge-scope">
                          {scopeLabel(item.validation_scope)}
                        </span>
                      </td>
                      <td>v{item.version_no}</td>
                      <td>{formatTime(item.updated_at)}</td>
                      <td>
                        <button
                          className="btn btn-primary btn-sm"
                          onClick={() => onOpenCase(item.id)}
                        >
                          打开工作台
                          <ArrowRight size={14} />
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {createError && <div className="panel-foot-error">{createError}</div>}
        </section>
      </main>

      {newOpen && (
        <div className="wb-modal-backdrop">
          <div className="wb-modal wb-new-modal" role="dialog" aria-modal="true" aria-label="新建咨询">
            <div className="wb-modal-head">
              <div>
                <span className="wb-eyebrow">第 {newStep} / 2 步</span>
                <h2>{newStep === 1 ? '这次咨询需要回应什么？' : '补充已有材料（可选）'}</h2>
              </div>
              <button className="wb-icon-button" onClick={closeNewForm} title="关闭">
                <X size={18} />
              </button>
            </div>
            {newStep === 1 ? (
              <div className="wb-form-grid">
                <label className="wb-form-field is-full">
                  <span>患者或家属的提问</span>
                  <textarea
                    value={formQuestion}
                    placeholder="粘贴本次咨询原文，保留家属或患者的原始表述。"
                    onChange={(event) => setFormQuestion(event.target.value)}
                  />
                </label>
                <label className="wb-form-field">
                  <span>咨询名称（可选）</span>
                  <input
                    value={formTitle}
                    placeholder="例如：反复咳嗽待核病例"
                    onChange={(event) => setFormTitle(event.target.value)}
                  />
                </label>
                <label className="wb-form-field">
                  <span>科室（可选）</span>
                  <input
                    value={formDepartment}
                    placeholder="例如：呼吸内科"
                    onChange={(event) => setFormDepartment(event.target.value)}
                  />
                </label>
                <div className="wb-form-field is-full">
                  <span>快速导入</span>
                  <div className="wb-import-row">
                    {templates.slice(0, 4).map((template) => (
                      <button
                        key={template.key}
                        className="btn btn-sm"
                        disabled={formLoading}
                        onClick={() => void importTemplate(template.key)}
                      >
                        {template.title}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            ) : (
              <div className="wb-form-grid">
                <label className="wb-form-field is-full">
                  <span>患者或家属的提问</span>
                  <textarea
                    value={formQuestion}
                    onChange={(event) => setFormQuestion(event.target.value)}
                  />
                </label>
                <label className="wb-form-field is-full">
                  <span>既往医生回复（每段用空行分隔）</span>
                  <textarea
                    value={formMaterials}
                    placeholder={'医生｜呼吸科｜时间 2019-10-12T15:04:32+08:00：回复内容'}
                    onChange={(event) => setFormMaterials(event.target.value)}
                  />
                </label>
              </div>
            )}
            {formError && (
              <div className="wb-alert is-warning">
                <AlertCircle size={15} />
                <span>{formError}</span>
              </div>
            )}
            <div className="wb-modal-actions">
              {newStep === 2 && (
                <button className="btn" onClick={() => setNewStep(1)}>
                  <ChevronLeft size={15} />
                  上一步
                </button>
              )}
              <button className="btn" onClick={closeNewForm}>
                取消
              </button>
              {newStep === 1 ? (
                <button className="btn btn-primary" onClick={() => setNewStep(2)}>
                  下一步
                  <ArrowRight size={15} />
                </button>
              ) : (
                <button
                  className="btn btn-primary"
                  disabled={formLoading}
                  onClick={() => void createFromForm()}
                >
                  {formLoading ? <Loader2 className="spin" size={15} /> : <FilePlus2 size={15} />}
                  整理接诊材料
                </button>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
