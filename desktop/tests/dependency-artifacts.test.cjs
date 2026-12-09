const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const vm = require('node:vm');
const React = require('react');
const { create, act } = require('react-test-renderer');
const { build } = require('esbuild');

let graphModule, DependsOn;
test.before(async () => {
  const result = await build({ entryPoints: [path.join(__dirname, '../src/monitor-graph.ts')],
    bundle: true, platform: 'node', format: 'cjs', write: false });
  const module = { exports: {} };
  vm.runInNewContext(result.outputFiles[0].text, { module, exports: module.exports, structuredClone });
  graphModule = module.exports;
  // The inspector component resolves the real React from this package.
  const folder = await fs.mkdtemp(path.join(__dirname, '../node_modules/.depends-on-check-'));
  const output = path.join(folder, 'depends-on.cjs');
  await build({ entryPoints: [path.join(__dirname, '../src/DependsOn.tsx')], outfile: output,
    bundle: true, platform: 'node', format: 'cjs', external: ['react'], jsx: 'automatic' });
  ({ DependsOn } = require(output));
  await fs.rm(folder, { recursive: true, force: true });
});

const task = (id, parent_id, dependencies = [], dependency_artifacts) => ({ task_id: id, title: `Title ${id}`, parent_id,
  schema_version: 2, task_name: `task-${id}`, dependencies, active: true, status: 'pending', replaced_by: [],
  ...(dependency_artifacts === undefined ? {} : { dependency_artifacts }) });
const title = id => `Title ${id}`;

test('dependency relations carry trimmed non-empty artifacts and folding keeps each one', () => {
  const graph = { tasks: [task('S', null), task('1', 'S'), task('2', 'S'),
    task('T', null, ['1', '2'], { 1: '  graftling 0.14.2 wheel ', 2: 'desktop build' }),
    task('U', null, ['T'], { T: '   ' })] };
  const relations = graphModule.taskRelations(graph);
  assert.deepEqual(relations.map(item => [item.source, item.target, item.artifact]),
    [['1', 'T', 'graftling 0.14.2 wheel'], ['2', 'T', 'desktop build'], ['T', 'U', undefined]]);
  assert.ok(!('artifact' in relations[2]), 'a blank artifact is not projected');

  const folded = graphModule.monitorGraph(graph, new Set());
  const edge = folded.edges.find(item => item.source === 'S' && item.target === 'T');
  assert.equal(edge.relations.length, 2);
  assert.deepEqual([...edge.relations].map(item => item.artifact), ['graftling 0.14.2 wheel', 'desktop build']);
  assert.deepEqual([...graphModule.edgeArtifacts(edge.relations)], ['graftling 0.14.2 wheel', 'desktop build']);
  assert.equal(graphModule.edgeLabel(edge, 80), 'graftling 0.14.2 wheel · desktop build');
  assert.equal(graphModule.edgeLabel(edge), 'graftling 0.14.2 wheel · desktop bu…');

  const open = graphModule.monitorGraph(graph, new Set(['S']));
  for (const [source, artifact] of [['1', 'graftling 0.14.2 wheel'], ['2', 'desktop build']]) {
    const direct = open.edges.find(item => item.source === source && item.target === 'T');
    assert.deepEqual([...direct.relations].map(item => item.artifact), [artifact]);
  }
});

test('legacy tasks without or with empty dependency_artifacts project plain dependencies', () => {
  const graph = { tasks: [task('A', null), task('B', null, ['A']), task('C', null, ['B'], {}),
    task('D', null, ['C'], null), task('E', null, ['D'], { D: 7 })] };
  const relations = graphModule.taskRelations(graph);
  assert.equal(relations.length, 4);
  assert.ok(relations.every(item => !('artifact' in item)));
  const result = graphModule.monitorGraph(graph, new Set());
  for (const edge of result.edges) {
    assert.equal(graphModule.edgeLabel(edge), null, 'a single plain edge has no pill');
    assert.equal(graphModule.relationText(edge.relations[0], title),
      `#${edge.source} Title ${edge.source} → #${edge.target} Title ${edge.target}`);
  }
});

test('pill text is truncated with an ellipsis while hover text stays complete', () => {
  const long = 'graftling 0.14.2 wheel and signed source archive';
  const relation = { source: '707', target: '710', kind: 'dependency', artifact: long };
  const pill = graphModule.edgeLabel({ kinds: ['dependency'], relations: [relation] });
  assert.equal([...pill].length, graphModule.EDGE_LABEL_LIMIT);
  assert.ok(pill.endsWith('…'));
  assert.ok(long.startsWith(pill.slice(0, -1)));
  assert.equal(graphModule.relationText(relation, title), `#707 Title 707 —[${long}]→ #710 Title 710`);

  // Duplicates fold once, ordered by source id; compound kinds keep their existing name.
  const relations = [{ source: '9', target: 'T', kind: 'dependency', artifact: 'wheel' },
    { source: '1', target: 'T', kind: 'dependency', artifact: 'docs' },
    { source: '5', target: 'T', kind: 'dependency', artifact: 'wheel' },
    { source: 'T', target: '1', kind: 'acceptance', event_id: 'e1' }];
  assert.equal(graphModule.edgeLabel({ kinds: ['dependency'], relations }), 'docs · wheel');
  assert.equal(graphModule.edgeLabel({ kinds: ['dependency', 'acceptance'], relations: relations.slice(3) }),
    'Dependency + Accepted delivery');
  assert.equal(graphModule.edgeLabel({ kinds: ['dependency', 'acceptance'], relations }),
    'Dependency + Accepted delivery · do…');
  assert.equal(graphModule.relationText(relations[3], title), '#T Title T accepted into #1 Title 1 · e1');
});

test('inspector Depends on shows the consumed artifact beside each link, plain ids otherwise', () => {
  const selected = [];
  const render = item => {
    let renderer;
    act(() => { renderer = create(React.createElement(DependsOn, { task: item, select: id => selected.push(id) })); });
    return renderer;
  };
  const current = render(task('710', null, ['707', '708'], { 707: 'graftling 0.14.2 wheel', 708: '' }));
  const text = node => typeof node === 'string' ? node : (node.children ?? []).map(text).join('');
  assert.equal([].concat(current.toJSON()).map(text).join(''), '#707 (graftling 0.14.2 wheel), #708');
  const buttons = current.root.findAllByType('button');
  assert.deepEqual(buttons.map(button => [].concat(button.props.children).join('')), ['#707', '#708']);
  act(() => buttons[0].props.onClick());
  assert.deepEqual(selected, ['707']);

  const legacy = render(task('9', null, ['8']));
  assert.equal([].concat(legacy.toJSON()).map(text).join(''), '#8');
  assert.equal(legacy.root.findAllByProps({ className: 'd-inspector-artifact' }).length, 0);
  assert.equal(render(task('1', null, [])).toJSON(), 'No tasks');
});
