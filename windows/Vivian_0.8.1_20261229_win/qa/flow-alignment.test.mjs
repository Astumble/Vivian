import test from "node:test";
import assert from "node:assert/strict";
import {createAlignment} from "../app/src/vivian_agent/ui/app/flow-alignment.js";

const node = (x, y, s=1) => ({x, y, s});
const lines = (result, axis) => result.guides.filter(g => g.axis === axis).map(g => [g.at, g.marks]);

test("同一行显示上下边和中心，边线标出四个角，中心线只连中心", () => {
  const drag = createAlignment([node(370,45)], [node(0,0)]);
  const result = drag(11,-43);
  assert.deepEqual([result.dx,result.dy], [11,-45]);
  assert.deepEqual(lines(result,"x"), []);
  assert.deepEqual(lines(result,"y"), [
    [0,[0,228,381,609]], [54,[114,495]], [108,[0,228,381,609]]
  ]);
});

test("同一列显示左右边和竖向中心线，反向拖动仍从上画到下", () => {
  const drag = createAlignment([node(45,0)], [node(0,300)]);
  const result = drag(-49,10);
  assert.deepEqual([result.dx,result.dy], [-45,10]);
  assert.deepEqual(lines(result,"y"), []);
  assert.deepEqual(lines(result,"x"), [
    [0,[10,118,300,408]], [114,[64,354]], [228,[10,118,300,408]]
  ]);
});

test("矩阵中的两个轴分别吸附不同节点，端点使用最终位置", () => {
  const drag = createAlignment([node(80,200)], [node(0,0),node(320,0),node(320,300)]);
  const result = drag(-78,104);
  assert.deepEqual([result.dx,result.dy], [-80,100]);
  assert.equal(result.guides.length,6);
  assert.deepEqual(lines(result,"x")[1], [114,[54,354]]);
  assert.deepEqual(lines(result,"y")[1], [354,[114,434]]);
});

test("边缘与中心交叉对齐，底边可以贴齐另一节点的顶边", () => {
  const drag = createAlignment([node(170,150)], [node(0,0),node(300,0),node(0,324)]);
  const result = drag(19,62);
  assert.deepEqual([result.dx,result.dy], [16,66]);
  assert.deepEqual(lines(result,"x"), [[300,[0,108,270]],[414,[54,216,324]]]);
  assert.deepEqual(lines(result,"y"), [[324,[0,186,228,414]]]);
});

test("吸附范围固定为 6 个屏幕像素，脱离后不累计偏差，Alt 可绕过", () => {
  const drag = createAlignment([node(420,0)], [node(0,0)]);
  for (const scale of [.5,1,2,4]) {
    assert.equal(drag(0,6,scale).dy, 0);
    assert.deepEqual(drag(0,7,scale), {dx:0,dy:7/scale,guides:[]});
    assert.deepEqual(drag(0,4,scale,true), {dx:0,dy:4/scale,guides:[]});
  }
});

test("按缩放后的卡片尺寸找最近的参考线，合并同一行的多个节点", () => {
  const drag = createAlignment([node(700,10,.5)], [node(0,0),node(320,0),node(1100,6)]);
  const result = drag(0,-8);
  assert.equal(result.dy,-10);
  assert.deepEqual(lines(result,"y"), [[0,[0,228,320,548,700,814]], [54,[114,434,700,814]]]);
});

test("多选使用整体外框，重复拖动用初始坐标，无参照时自由移动", () => {
  const moving = [node(0,25),node(300,25)];
  const drag = createAlignment(moving,[node(900,0)]);
  const first = drag(10,-23);
  assert.deepEqual(lines(first,"y")[1],[54,[274,1014]]);
  moving[0].x += first.dx;
  assert.deepEqual(drag(10,-23),first);
  assert.deepEqual(createAlignment(moving,[])(2,4,.5),{dx:4,dy:8,guides:[]});
});
