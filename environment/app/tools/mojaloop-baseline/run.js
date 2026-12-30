'use strict';

// Default: run the actual upstream facade.test.js. See baseline.js for the
// synthetic old->new migration baseline.
const harness = require('./harness');

if (process.argv.includes('--selftest')) {
  require(harness.testPath);
} else {
  const baseline = require('./baseline');
  baseline.main(process.argv.slice(2)).catch((error) => {
    console.error(error && error.stack ? error.stack : String(error));
    process.exitCode = 1;
  });
}
