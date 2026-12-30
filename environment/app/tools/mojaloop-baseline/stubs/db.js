'use strict';

// Controlled dependency adapter. The upstream facade/test supplies Db.query,
// Db.getKnex and table stubs through Sinon. This object is intentionally mutable
// so the actual upstream test can install those stubs without a MySQL service.
module.exports = {};
