-- CARDS: cards with a RAW token (SYS_GUID) and card transactions. Offline path (RAW on 19c: MOLT finding #17).
CREATE TABLE cards (
  card_id      NUMBER(12) PRIMARY KEY,
  account_id   NUMBER(12) NOT NULL,
  token        RAW(16) DEFAULT SYS_GUID() NOT NULL,
  last4        CHAR(4) NOT NULL,
  network      VARCHAR2(10) NOT NULL,
  expires      DATE NOT NULL,
  is_virtual   NUMBER(1) DEFAULT 0);
CREATE TABLE card_txns (
  txn_id       NUMBER(14) PRIMARY KEY,
  card_id      NUMBER(12) NOT NULL REFERENCES cards,
  merchant     VARCHAR2(60) NOT NULL,
  mcc          CHAR(4),
  amount       NUMBER(12,2) NOT NULL,
  txn_time     DATE NOT NULL,
  declined     NUMBER(1) DEFAULT 0);
INSERT /*+ APPEND */ INTO cards (card_id, account_id, last4, network, expires, is_virtual)
SELECT id, 1 + MOD(id * 3, 800 * &scale_k), LPAD(MOD(id * 7919, 10000), 4, '0'), DECODE(MOD(id, 3), 0, 'VISA', 1, 'MC', 'AMEX'),
       ADD_MONTHS(DATE '2026-01-01', MOD(id, 48)), DECODE(MOD(id, 7), 0, 1, 0)
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 600 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO card_txns
SELECT id, 1 + MOD(id * 7, 600 * &scale_k), 'Merchant ' || MOD(id * 13, 5000), LPAD(5000 + MOD(id, 900), 4, '0'),
       ROUND(1 + MOD(id * 7919, 50000) / 100, 2), DATE '2025-01-01' + MOD(id * 31, 300) + MOD(id * 104729, 86400) / 86400,
       DECODE(MOD(id, 40), 0, 1, 0)
FROM (SELECT (c.n - 1) * 1000000 + (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b, (SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 2) c)
WHERE id <= 1200 * &scale_k;
COMMIT;
CREATE INDEX card_txns_card_ix ON card_txns (card_id);
