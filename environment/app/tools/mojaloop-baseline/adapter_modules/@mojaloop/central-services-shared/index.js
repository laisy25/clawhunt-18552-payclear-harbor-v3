'use strict';
const Enum = {
  ABORTED: 'ABORTED',
  PENDING_SETTLEMENT: 'PENDING_SETTLEMENT',
  Settlements: {
    SettlementWindowState: { OPEN: 'OPEN', PROCESSING: 'PROCESSING', CLOSED: 'CLOSED' },
    SettlementGranularity: { GROSS: 'GROSS', NET: 'NET' }
  },
  Accounts: {
    LedgerEntryType: { PRINCIPLE_VALUE: 'PRINCIPLE_VALUE' },
    TransferParticipantRoleType: { PAYER_DFSP: 'PAYER_DFSP', PAYEE_DFSP: 'PAYEE_DFSP' }
  }
};
module.exports = { Enum };
