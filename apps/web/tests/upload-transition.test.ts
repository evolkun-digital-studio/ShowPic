// The upload step never jumps ahead on its own: photos are collected (front first, back optional) and uploaded
// only when the user presses Continue, so a back photo can follow the front. Bottom/pants must still get through.
import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  BACKEND_CATEGORY, canContinueUpload, placeUploadPhoto, placeUploadPhotos, removeUploadPhoto, swapUploadPhotos,
  type UploadPhotos,
} from "../src/config/studio.ts";

const none: UploadPhotos<string> = { front: null, back: null };

describe("garment upload step", () => {
  it("puts each photo in the slot it was added to, and waits for Continue", () => {
    const one = placeUploadPhoto(none, "front", "front.jpg");
    assert.deepEqual(one, { front: "front.jpg", back: null });
    assert.deepEqual(placeUploadPhoto(one, "back", "back.jpg"), { front: "front.jpg", back: "back.jpg" });
  });

  it("replaces only the slot it was dropped on", () => {
    const two = { front: "f.jpg", back: "b.jpg" };
    assert.deepEqual(placeUploadPhoto(two, "back", "b2.jpg"), { front: "f.jpg", back: "b2.jpg" });
    assert.deepEqual(placeUploadPhoto(two, "front", "f2.jpg"), { front: "f2.jpg", back: "b.jpg" });
  });

  it("never keeps a back without a front", () => {
    assert.deepEqual(placeUploadPhoto(none, "back", "b.jpg"), { front: "b.jpg", back: null });
  });

  it("fills front then back when two photos are dropped on the front, ignoring extras", () => {
    assert.deepEqual(placeUploadPhotos(none, "front", ["f", "b", "x"]), { front: "f", back: "b" });
    assert.deepEqual(placeUploadPhotos({ front: "f", back: null }, "back", ["b"]), { front: "f", back: "b" });
  });

  it("swaps front and back only when both exist", () => {
    assert.deepEqual(swapUploadPhotos({ front: "f", back: "b" }), { front: "b", back: "f" });
    assert.deepEqual(swapUploadPhotos({ front: "f", back: null }), { front: "f", back: null });
  });

  it("promotes the back when the front is removed", () => {
    assert.deepEqual(removeUploadPhoto({ front: "f", back: "b" }, "front"), { front: "b", back: null });
    assert.deepEqual(removeUploadPhoto({ front: "f", back: "b" }, "back"), { front: "f", back: null });
  });

  it("continues with a front photo and a chosen type, including Bottom/pants", () => {
    assert.equal(BACKEND_CATEGORY.Bottom, "trousers");
    assert.equal(canContinueUpload("Bottom", { front: "f", back: null }), true);
    assert.equal(canContinueUpload("Top", { front: "f", back: "b" }), true);
    assert.equal(canContinueUpload(null, { front: "f", back: null }), false);
    assert.equal(canContinueUpload("Top", none), false);
  });
});
