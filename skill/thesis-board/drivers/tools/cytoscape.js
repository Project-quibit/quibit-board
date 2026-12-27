// Cytoscape.js（无界面）：读网络，算连通片、桥接文献、聚类，回写坐标。用法：node cytoscape.js 模块目录 输入.json 输出.tsv
const [, , mod, src, out] = process.argv, fs = require('fs'), cy = require(mod)({ headless: true, styleEnabled: true, elements: JSON.parse(fs.readFileSync(src, 'utf8')).elements });
const comp = cy.elements().components(), cid = {}; comp.sort((a, b) => b.nodes().length - a.nodes().length).forEach((c, i) => c.nodes().forEach(n => cid[n.id()] = i));
const pr = cy.elements().pageRank(), giant = comp[0], biconn = giant.hopcroftTarjanBiconnected ? giant.hopcroftTarjanBiconnected({}) : { cut: cy.collection() }, cut = new Set(biconn.cut.nodes().map(n => n.id()));
const mcl = giant.markovClustering({ attributes: [e => e.data('weight')], inflateFactor: 2 }), k = {}; mcl.forEach((c, i) => c.forEach(n => k[n.id()] = i));
const l = cy.layout({ name: 'cose', animate: false, randomize: false, numIter: 300 }); l.run();
fs.writeFileSync(out, 'id\tcomponent\tpagerank\tcut\tcluster\tx\ty\n' + cy.nodes().map(n => [n.id(), cid[n.id()], pr.rank(n).toFixed(6), cut.has(n.id()) ? 1 : 0, k[n.id()] ?? '', n.position('x').toFixed(2), n.position('y').toFixed(2)].join('\t')).join('\n') + '\n');
console.log(`nodes=${cy.nodes().length} edges=${cy.edges().length} components=${comp.length} cut=${cut.size} clusters=${mcl.length}`);
process.exit(0);
