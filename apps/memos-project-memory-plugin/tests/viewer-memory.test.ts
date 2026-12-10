import { test } from 'node:test';
import assert from 'node:assert/strict';

class Element {
  children: Element[] = [];
  attributes: Record<string, string> = {};
  listeners: Record<string, () => void | Promise<void>> = {};
  className = ''; textContent = ''; value = ''; hidden = false; disabled = false;
  readonly tag: string;
  constructor(tag: string) { this.tag = tag; }
  append(...children: Element[]) { this.children.push(...children); }
  replaceChildren(...children: Element[]) { this.children = children; this.textContent = ''; }
  setAttribute(name: string, value: string) { this.attributes[name] = value; }
  addEventListener(name: string, fn: () => void | Promise<void>) { this.listeners[name] = fn; }
  onclick?: () => void | Promise<void>;
  onchange?: () => void | Promise<void>;
  get text(): string { return this.textContent + this.children.map(child => child.text).join(''); }
  buttons(): Element[] { return this.children.flatMap(child => [...(child.tag === 'button' ? [child] : []), ...child.buttons()]); }
}

test('the memory page loads real Topic groups lazily and renders literal evidence', async () => {
  const elements = new Map<string, Element>();
  const lookup = (id: string) => {
    if (!elements.has(id)) elements.set(id, new Element(id));
    return elements.get(id)!;
  };
  (globalThis as any).document = { createElement: (tag: string) => new Element(tag), querySelector: lookup };
  // @ts-expect-error Viewer JavaScript deliberately has no TypeScript declarations.
  const { renderProjectMemory } = await import('../viewer/memory.js');
  const calls: URL[] = [];
  const API = async (path: string) => {
    const url = new URL(path, 'http://127.0.0.1:58232');
    calls.push(url);
    if (url.pathname.endsWith('spaces')) return [
      { scopeId: 'scope', spaceId: 'demo', projectName: 'Sample', name: 'Demo', agentType: 'codex-cli', root: '/tmp/sample' },
      { scopeId: 'other', spaceId: 'empty', projectName: 'Empty', name: 'Empty', agentType: 'codex-cli', root: '/tmp/empty' },
    ];
    assert.equal(url.searchParams.get('page'), '1');
    if (url.pathname.endsWith('topics')) return {
      size: 20, page: 1, total: 1, items: url.searchParams.get('spaceId') === 'demo'
        ? [{ id: 'topic', name: 'Release report', summary: 'A summary', description: 'Full details' }] : [],
    };
    assert.equal(url.searchParams.get('topicId'), 'topic');
    assert.equal(url.searchParams.get('topicPage'), '1');
    const type = url.searchParams.get('type');
    return { total: 1, page: 1, size: 20, items: [{ id: 'entry', content: `Actual ${type}`, sources: [{ quote: '<script>literal</script>' }] }] };
  };
  await renderProjectMemory(API, () => true);
  assert.match(lookup('#memory-topics').text, /Release report/);
  assert.match(lookup('#memory-entries').text, /Actual decision/);
  for (const [label, type] of [['经验', 'experience'], ['进展', 'timeline']]) {
    const tab = lookup('#memory-types').buttons().find(button => button.text.includes(label));
    assert.ok(tab);
    await tab.listeners.click?.();
    assert.equal(calls.at(-1)?.searchParams.get('type'), type);
    assert.match(lookup('#memory-entries').text, /<script>literal<\/script>/);
  }
  const scope = lookup('#memory-space');
  scope.value = scope.children[1]!.value;
  await scope.onchange?.();
  assert.match(lookup('#memory-topics').text, /暂无已提交/);
  assert.equal(lookup('#memory-entries').text, '');
  assert.equal(calls.at(-1)?.searchParams.get('spaceId'), 'empty');
});
