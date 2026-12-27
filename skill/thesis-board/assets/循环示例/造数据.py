# -*- coding: utf-8 -*-
"""编造两份分层整群抽样的调查，只供示例跑通流程，不代表任何真实结果。用法：python 造数据.py 输出目录"""
import os, sys
import numpy as np
def make(name, seed, strata, out, effect):
    r = np.random.default_rng(seed); L = ["stratum\tcluster\tweight\tage\tfemale\tshort_sleep\tmyopia"]
    for s in range(strata):
        for c in range(4):
            u = r.normal(0, .25)
            for _ in range(40):
                age, f, w = int(r.integers(7, 18)), int(r.integers(0, 2)), float(r.uniform(.5, 2)); x = int(r.random() < .3); p = 1 / (1 + np.exp(-(-2.6 + .16 * (age - 7) + .15 * f + effect * x + u))); L.append(f"{s}\t{s}_{c}\t{w:.4f}\t{age}\t{f}\t{x}\t{int(r.random() < p)}")
    open(os.path.join(out, name + ".tsv"), "w", encoding="utf-8", newline="\n").write("\n".join(L) + "\n")
if __name__ == "__main__":
    o = sys.argv[1]; os.makedirs(o, exist_ok=True); make("甲库", 11, 60, o, .55); make("乙库", 12, 50, o, .50)
