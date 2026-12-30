'use strict';
class MLNumber {
  constructor(value) { this.value = value; }
  toNumber() { return Number(this.value); }
  toString() { return String(this.value); }
}
module.exports = MLNumber;
