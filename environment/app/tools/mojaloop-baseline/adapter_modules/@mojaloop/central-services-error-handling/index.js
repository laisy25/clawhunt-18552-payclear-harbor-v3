'use strict';
const Enums = { FSPIOPErrorCodes: { VALIDATION_ERROR: 'VALIDATION_ERROR', INTERNAL: 'INTERNAL' } };
const Factory = {
  createFSPIOPError: (code, message) => {
    const error = new Error(String(message));
    error.fsipiopErrorCode = code;
    return error;
  },
  reformatFSPIOPError: (error) => error
};
module.exports = { Factory, Enums };
