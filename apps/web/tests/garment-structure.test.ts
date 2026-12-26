import assert from "node:assert/strict";
import { test } from "node:test";
import { establishedAttribute, lengthFields } from "../src/lib/garment-structure.ts";

const read = (value: string | null, confidence: number) => ({ structure: { attributes: { sleeve_length: { value, confidence } } } });

test("a confident reading is used, an unsure one is asked about", () => {
  assert.equal(establishedAttribute(read("full", 0.95), "sleeve_length"), "full");
  assert.equal(establishedAttribute(read("short", 0.4), "sleeve_length"), null);
  assert.equal(establishedAttribute(read(null, 0.9), "sleeve_length"), null);
  assert.equal(establishedAttribute(undefined, "sleeve_length"), null);
});

test("what the brand picked wins over what was read", () => {
  const g = { ...read("short", 0.95), confirmed: { sleeve_length: "full" } };
  assert.equal(establishedAttribute(g, "sleeve_length"), "full");
});

test("only the lengths that exist on a garment are asked for", () => {
  assert.deepEqual(lengthFields("Top"), { sleeve: true, leg: false });
  assert.deepEqual(lengthFields("Bottom"), { sleeve: false, leg: true });
  assert.deepEqual(lengthFields("Dress"), { sleeve: true, leg: true });
});
