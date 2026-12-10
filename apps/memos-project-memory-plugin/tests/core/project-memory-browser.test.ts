import assert from 'node:assert/strict';
import { once } from 'node:events';
import { mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { createLocalServer } from '../../src/server/http.ts';
import { PluginService } from '../../src/server/service.ts';

test('the Viewer lists bound Topics and pages their entries without reading another Space', async t => {
  const directory = mkdtempSync(join(tmpdir(), 'pm-topic-browser-'));
  const service = new PluginService(directory, { home: directory, codexRoots: [] });
  service.configure({ apiMode: 'oss', baseUrl: 'http://localhost:9801/product' });
  const server = createLocalServer(service);
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  const address = server.address();
  assert.ok(address && typeof address !== 'string');
  const base = `http://127.0.0.1:${address.port}/api/project-memory/`;
  t.after(async () => {
    await new Promise<void>(resolve => server.close(() => resolve()));
    service.close();
    rmSync(directory, { recursive: true, force: true });
  });
  const binding = service.store.bindProject('Project', '/fixture/project', 'bound', service.config.value.baseUrl, 'codex-cli', 'Project Space');
  const selectors = new URLSearchParams({ scopeId: binding.scopeId, spaceId: 'bound' });
  const calls: unknown[] = [];
  let beforeEntriesReturn: (() => void) | undefined;
  service.cloud.call = async <T>(endpoint: string, body: unknown) => {
    assert.equal(endpoint, 'get/memory');
    const input = body as Record<string, unknown>;
    calls.push(input);
    if (input.space_id) return { total: 21, topic_detail_list: [{ id: 'topic-one', space_id: 'bound', topic_name: 'Report', topic_summary: 'Summary' }] } as T;
    beforeEntriesReturn?.();
    return { total: 22, entry_detail_list: [{ id: 'entry', content: 'Published report' }] } as T;
  };
  const spaces = await fetch(base + 'spaces');
  assert.equal(spaces.status, 200);
  assert.deepEqual(await spaces.json(), [{ scopeId: binding.scopeId, spaceId: 'bound', name: 'Project Space', projectName: 'Project', agentType: 'codex-cli', root: '/fixture/project' }]);
  const topics = await fetch(base + 'topics?' + selectors);
  assert.equal(topics.status, 200);
  assert.deepEqual(await topics.json(), { total: 21, page: 1, size: 20, items: [{ id: 'topic-one', name: 'Report', summary: 'Summary', description: '', updatedAt: null }] });
  const entries = await fetch(base + 'entries?' + selectors + '&topicId=topic-one&type=timeline&topicPage=2&page=2');
  assert.equal(entries.status, 200);
  assert.deepEqual(await entries.json(), { total: 22, page: 2, size: 20, items: [{ id: 'entry', content: 'Published report' }] });
  assert.deepEqual(calls, [
    { space_id: 'bound', page: 1, size: 20 },
    { space_id: 'bound', page: 2, size: 20 },
    { topic_id: 'topic-one', type: 'timeline', page: 2, size: 20 },
  ]);

  const other = await fetch(base + 'entries?' + selectors + '&topicId=unrelated&type=decision');
  assert.equal(other.status, 400);
  assert.deepEqual(calls.at(-1), { space_id: 'bound', page: 1, size: 20 });
  const before = calls.length;
  selectors.set('spaceId', 'unbound');
  assert.equal((await fetch(base + 'topics?' + selectors)).status, 400);
  selectors.set('spaceId', 'bound');
  assert.equal((await fetch(base + 'entries?' + selectors + '&topicId=topic-one&type=episode')).status, 400);
  assert.equal(calls.length, before);

  beforeEntriesReturn = () => service.unbind(binding.scopeId, 'bound');
  const detached = await fetch(base + 'entries?' + selectors + '&topicId=topic-one&type=decision');
  assert.equal(detached.status, 400);
  assert.doesNotMatch(await detached.text(), /Published report/);
  assert.deepEqual(await (await fetch(base + 'spaces')).json(), []);
});
