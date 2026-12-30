'use strict';

// Controlled offline execution boundary for the pinned Mojaloop
// central-settlement facade. The original facade.js and facade.test.js are
// executed unchanged. Database access, logger, settlement-model lookup, the
// Mojaloop support packages and numeric type are controlled adapters; no MySQL
// service is present.
const path = require('path');
const Module = require('module');

process.env.NODE_PATH =
  path.join(__dirname, 'node_modules') + path.delimiter + path.join(__dirname, 'adapter_modules') +
  (process.env.NODE_PATH ? path.delimiter + process.env.NODE_PATH : '');
Module._initPaths();

const vendorRoot = path.resolve(__dirname, '../../vendor/mojaloop/central-settlement');
const stubs = path.join(__dirname, 'stubs');
const originalResolve = Module._resolveFilename;

Module._resolveFilename = function resolve(request, parent, isMain, options) {
  if (request.endsWith('/src/lib/db') || request.endsWith('/lib/db')) {
    return path.join(stubs, 'db.js');
  }
  if (request.endsWith('/src/shared/logger') || request.endsWith('/shared/logger')) {
    return path.join(stubs, 'logger.js');
  }
  if (
    request.endsWith('/src/models/settlement/settlementModel') ||
    request.endsWith('/settlement/settlementModel')
  ) {
    return path.join(stubs, 'settlementModel.js');
  }
  return originalResolve.call(this, request, parent, isMain, options);
};

const facade = require(path.join(vendorRoot, 'src/models/settlementWindow/facade.js'));
const db = require(path.join(stubs, 'db.js'));
const settlementModel = require(path.join(stubs, 'settlementModel.js'));
const logger = require(path.join(stubs, 'logger.js'));
const testPath = path.join(
  vendorRoot,
  'test/unit/models/settlementWindow/facade.test.js'
);

module.exports = { facade, db, settlementModel, logger, testPath, vendorRoot };
