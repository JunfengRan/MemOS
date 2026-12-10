import { dateText, el, errorText, t } from './view.js';

const $ = selector => document.querySelector(selector);
const groups = [
  ['decision', '决策'],
  ['experience', '经验'],
  ['timeline', '进展'],
];
let selectedSpace = '';
let selectedTopic = '';
let selectedType = 'decision';
let topicPage = 1;
let rendering = 0;

function button(text, run, className = 'secondary') {
  const node = el('button', text, className);
  node.type = 'button';
  node.addEventListener('click', run);
  return node;
}

function renderPager(target, result, load) {
  const pages = Math.ceil(result.total / result.size);
  if (pages <= 1 && result.page <= 1) return;
  const previous = button(t('← 上一页'), () => load(result.page - 1));
  const next = button(t('下一页 →'), () => load(result.page + 1));
  previous.disabled = result.page <= 1;
  next.disabled = result.page >= pages;
  const bar = el('div', '', 'pagination');
  bar.append(previous, el('span', t('第 {0} / {1} 页', result.page, Math.max(1, pages))), next);
  target.append(bar);
}

function renderEntry(entry, type) {
  const card = el('article', '', 'memory-entry');
  if (entry.time) card.append(el('time', dateText(entry.time), 'hint'));
  if (entry.content) card.append(el('p', entry.content, 'memory-text'));
  if (type === 'experience' && entry.card) {
    const facts = el('dl', '', 'metadata memory-experience');
    for (const [key, title] of [
      ['task_intent', '任务'], ['problem', '问题'], ['technical_context', '适用条件'],
      ['failed_shape', '失败做法'], ['principle', '可复用做法'], ['validation', '验证结果'],
    ]) {
      if (entry.card[key]) facts.append(el('dt', t(title)), el('dd', entry.card[key], 'memory-text'));
    }
    if (facts.children.length) card.append(facts);
  }
  const quotes = Array.isArray(entry.sources) ? entry.sources.filter(source => typeof source?.quote === 'string' && source.quote.trim()) : [];
  if (quotes.length) {
    const evidence = el('details', '', 'memory-evidence');
    evidence.append(el('summary', t('原文证据（{0}）', quotes.length)));
    for (const source of quotes) evidence.append(el('blockquote', source.quote, 'memory-text'));
    card.append(evidence);
  }
  return card;
}

export async function renderProjectMemory(api, isActive) {
  const render = ++rendering;
  const select = $('#memory-space'), topics = $('#memory-topics'), details = $('#memory-detail');
  const heading = $('#memory-topic'), tabs = $('#memory-types'), entries = $('#memory-entries');
  const active = () => render === rendering && isActive();
  let operation = 0, choices = [];
  const showMessage = (target, message, className = 'empty') => target.replaceChildren(el('div', message, className));
  const clearDetail = () => {
    details.hidden = true;
    heading.replaceChildren();
    tabs.replaceChildren();
    entries.replaceChildren();
  };
  const spaceKey = space => JSON.stringify([space.scopeId, space.spaceId]);

  async function loadEntries(query, topic, type, page) {
    const current = ++operation;
    selectedType = type;
    const buttons = groups.map(([key, label]) => {
      const tab = button(t(label), () => loadEntries(query, topic, key, 1));
      tab.setAttribute('aria-pressed', String(key === type));
      return tab;
    });
    tabs.replaceChildren(...buttons);
    showMessage(entries, t('正在读取条目…'));
    try {
      const params = new URLSearchParams({ ...query, topicId: topic.id, topicPage, type, page });
      const result = await api('/api/project-memory/entries?' + params);
      if (!active() || operation !== current) return;
      entries.replaceChildren(...result.items.map(entry => renderEntry(entry, type)));
      if (!result.items.length) showMessage(entries, t('该主题暂无这类条目。'));
      renderPager(entries, result, next => loadEntries(query, topic, type, next));
    } catch (error) {
      if (active() && operation === current) showMessage(entries, errorText(error.message), 'notice error');
    }
  }

  async function loadTopics(page, retainSelection = false) {
    const current = ++operation;
    const space = choices.find(choice => spaceKey(choice) === select.value);
    clearDetail();
    if (!space) {
      showMessage(topics, t('暂无已绑定的 Space。请先在「项目与空间」中绑定。'));
      return;
    }
    selectedSpace = spaceKey(space);
    topicPage = page;
    const query = { scopeId: space.scopeId, spaceId: space.spaceId };
    showMessage(topics, t('正在读取主题…'));
    try {
      const result = await api('/api/project-memory/topics?' + new URLSearchParams({ ...query, page }));
      if (!active() || operation !== current) return;
      const topic = (retainSelection && result.items.find(item => item.id === selectedTopic)) || result.items[0];
      const pick = (item, type) => {
        selectedTopic = item.id;
        for (const [index, node] of topicButtons.entries()) {
          const selected = result.items[index].id === item.id;
          node.className = 'session-select' + (selected ? ' selected' : '');
          node.setAttribute('aria-current', String(selected));
        }
        details.hidden = false;
        heading.replaceChildren(el('h2', item.name || item.id));
        if (item.updatedAt) heading.append(el('time', dateText(item.updatedAt), 'hint'));
        if (item.summary) heading.append(el('p', item.summary, 'memory-text'));
        if (item.description && item.description !== item.summary) {
          const description = el('details', '', 'memory-description');
          description.append(el('summary', t('主题详情')), el('p', item.description, 'memory-text'));
          heading.append(description);
        }
        return loadEntries(query, item, type, 1);
      };
      const topicButtons = result.items.map(item => button(item.name || item.id, () => pick(item, 'decision'), 'session-select'));
      topics.replaceChildren(...topicButtons);
      if (!topic) showMessage(topics, t('暂无已提交的主题。'));
      renderPager(topics, result, loadTopics);
      if (topic) await pick(topic, retainSelection && topic.id === selectedTopic ? selectedType : 'decision');
    } catch (error) {
      if (active() && operation === current) showMessage(topics, errorText(error.message), 'notice error');
    }
  }

  select.onchange = null;
  select.disabled = true;
  select.replaceChildren();
  clearDetail();
  showMessage(topics, t('正在读取空间…'));
  try {
    choices = await api('/api/project-memory/spaces');
    if (!active()) return;
    const options = choices.map(space => {
      const label = el('option', `${space.name || space.spaceId} · ${space.projectName} · ${space.agentType}`);
      label.value = spaceKey(space);
      label.title = space.root;
      return label;
    });
    select.replaceChildren(...options);
    const restore = options.some(option => option.value === selectedSpace);
    select.value = restore ? selectedSpace : options[0]?.value ?? '';
    select.disabled = !options.length;
    select.onchange = () => loadTopics(1);
    await loadTopics(restore ? topicPage : 1, restore);
  } catch (error) {
    if (active()) showMessage(topics, errorText(error.message), 'notice error');
  }
}
