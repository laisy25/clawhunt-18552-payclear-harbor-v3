'use strict';

// Executes the pinned upstream Mojaloop central-settlement close() on synthetic
// ordinary/FX window fixtures using controlled dependency adapters, then writes
// a synthetic v2.0.0 clearing-state-v1 projection for the migration baseline.
//
// What is real: facade.js (and the upstream regression in run.js --selftest)
// runs unchanged. The balance guard, transaction callback, content grouping and
// FX/ordinary SQL branch are executed by the upstream code.
//
// What is an adapter: MySQL/Knex, settlement-model lookup and logger are
// in-memory fakes; there is no MySQL service and the SQL is not executed by a
// database. The case data are synthetic; no customer production data is used.
const fs = require('fs');
const path = require('path');
const harness = require('./harness');

function parseArgs(argv) {
  const out = { fixture: null, template: null, out: null, trace: null, strict: false };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--strict') out.strict = true;
    else if (arg === '--fixture') out.fixture = argv[++i];
    else if (arg === '--template') out.template = argv[++i];
    else if (arg === '--out') out.out = argv[++i];
    else if (arg === '--trace') out.trace = argv[++i];
    else throw new Error(`unknown argument: ${arg}`);
  }
  if (!out.fixture || !out.out) throw new Error('--fixture and --out are required');
  return out;
}

function readJson(file) {
  return JSON.parse(fs.readFileSync(file, 'utf8'));
}

function makeKnex(window, trace) {
  const trx = { };
  const contentRows = [];
  const contentStateRows = window.models.map((model, index) => ({
    settlementWindowContentId: index + 1,
    settlementWindowContentStateChangeId: index + 1
  }));
  const balanced = window.positions.reduce((sum, row) => sum + Number(row.amount_minor), 0);

  function knex(table) {
    if (table === 'settlementWindow') {
      return {
        where: () => ({
          forUpdate: () => ({
            first: () => ({
              transacting: async () => ({ currentStateChangeId: 1 })
            })
          }),
          update: () => ({ transacting: async () => undefined })
        })
      };
    }
    if (table === 'settlementWindowStateChange') {
      return {
        where: () => ({
          first: () => ({ transacting: async () => ({ settlementWindowStateId: 'PROCESSING' }) })
        }),
        insert: () => ({ transacting: async () => 1 })
      };
    }
    if (table === 'settlementWindowContent') {
      return {
        transacting: () => ({
          insert: async (row) => {
            contentRows.push(row);
          }
        }),
        where: () => ({
          update: () => ({ transacting: async () => undefined })
        })
      };
    }
    if (table === 'settlementWindowContentStateChange AS swcsc') {
      return {
        join: () => ({
          select: () => ({
            where: () => ({ transacting: async () => contentStateRows })
          })
        })
      };
    }
    throw new Error(`unexpected table adapter: ${table}`);
  }

  knex.transaction = async (callback) => {
    try {
      return await callback(trx);
    } catch (error) {
      trace.rollbacks.push(error && error.message ? error.message : String(error));
      throw error;
    }
  };

  knex.raw = (sql, bindings) => {
    const text = String(sql);
    trace.sql.push(text);
    trace.bindings.push(bindings ? bindings.map(String) : []);
    if (text.includes('SELECT DISTINCT')) {
      const rows = window.distinct || window.models.map((model) => ({
        ledgerAccountTypeId: model.ledgerAccountTypeId,
        currencyId: model.currencyId,
        settlementModelId: model.settlementModelId
      }));
      return { transacting: async () => [rows] };
    }
    if (text.includes('settlementWindowContentStateChange (')) {
      return { __raw: text };
    }
    return { transacting: async () => undefined };
  };

  knex.from = (arg) => {
    if (typeof arg === 'string' && arg === 'tmp_swc_agg') {
      return {
        sum: () => ({
          first: () => ({
            transacting: async () => ({ balanced: window.balanced !== undefined ? window.balanced : balanced })
          })
        })
      };
    }
    if (arg && typeof arg === 'object' && arg.__raw) {
      return { insert: () => ({ transacting: async () => undefined }) };
    }
    throw new Error(`unexpected from adapter: ${String(arg)}`);
  };

  trace.contentRows = contentRows;
  trace.contentStateChangeRows = contentStateRows;
  trace.computedBalanced = balanced;
  return knex;
}

async function runWindow(window, trace) {
  const knex = makeKnex(window, trace);
  harness.db.getKnex = async () => knex;
  harness.settlementModel.getAll = async () => window.models;
  const result = await harness.facade.close(window.facade_window_id, 'synthetic baseline close');
  return result;
}

async function main(argv) {
  const args = parseArgs(argv);
  const fixture = readJson(args.fixture);
  const windows = Array.isArray(fixture.windows) ? fixture.windows : [];
  const state = args.template
    ? readJson(args.template)
    : { schema: 'clearing-state-v1', windows: {} };
  if (!state.windows || typeof state.windows !== 'object') state.windows = {};
  const trace = {
    schema: 'mojaloop-baseline-trace-v1',
    windows: [],
    errors: [],
    rollbacks: [],
    contentRows: [],
    contentStateChangeRows: []
  };
  let failed = false;
  for (const window of windows) {
    const traceWindow = {
      date: window.date,
      facade_window_id: window.facade_window_id,
      models: window.models,
      positions: window.positions,
      transfers: window.transfers || [],
      sql: [],
      bindings: [],
      contentRows: [],
      contentStateChangeRows: [],
      rollbacks: []
    };
    try {
      const result = await runWindow(window, traceWindow);
      traceWindow.result = result;
      traceWindow.closed = result === true;
      const legacy = window.legacy;
      if (!legacy) throw new Error(`window ${window.date} has no legacy projection`);
      state.windows[window.date] = legacy;
      trace.windows.push(traceWindow);
      trace.contentRows = trace.contentRows.concat(traceWindow.contentRows);
      trace.contentStateChangeRows = trace.contentStateChangeRows.concat(traceWindow.contentStateChangeRows);
    } catch (error) {
      failed = true;
      traceWindow.error = error && error.message ? error.message : String(error);
      traceWindow.closed = false;
      trace.errors.push({ date: window.date, error: traceWindow.error });
      trace.windows.push(traceWindow);
      trace.rollbacks = trace.rollbacks.concat(traceWindow.rollbacks);
    }
  }
  fs.writeFileSync(args.out, `${JSON.stringify(state, null, 2)}\n`);
  if (args.trace) fs.writeFileSync(args.trace, `${JSON.stringify(trace, null, 2)}\n`);
  process.stdout.write(`${JSON.stringify({
    out: args.out,
    windows: Object.keys(state.windows),
    trace_windows: trace.windows.length,
    errors: trace.errors.length,
    rollbacks: trace.rollbacks.length
  })}\n`);
  if (failed && args.strict) process.exitCode = 1;
}

module.exports = { main, makeKnex, runWindow };
