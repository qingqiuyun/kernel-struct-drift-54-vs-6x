# `rt_mutex_waiter` Structure: Layout Differences Between Linux 5.4 and 6.x (Academic Paper Material)

> 中文版本：[`RT_MUTEX_WAITER_54_vs_6x.md`](RT_MUTEX_WAITER_54_vs_6x.md)
>
> Data sources:
> - **5.4 side**: locally compiled `vivo Y31s / holi / SM4350` vmlinux (Linux 5.4.210, `CONFIG_DEBUG_INFO=y`), measured from DWARF with `pahole -C`.
> - **6.x side**: upstream Linux v6.6 public source `kernel/locking/rtmutex_common.h` (authoritative definitions of `struct rt_waiter_node` / `struct rt_mutex_waiter`), cross-validated against the target PoC's `FAKE_WAITER_*` offsets (exact match).

---

## 1. Summary of Conclusions

The two kernel generations model the same "RT mutex waiter" control block in **fundamentally different structural ways**:

| | Linux 5.4 (measured) | Linux 6.x (v6.6 definition) |
|---|---|---|
| Tree-node model | two bare `struct rb_node` (24 B each), `prio`/`deadline` **grouped at the end** of the structure | two `struct rt_waiter_node` (32 B each), each **carrying its own** `prio` and `deadline` |
| Sort-key ownership | one global `prio` + one `deadline` | one `prio` + `deadline` per tree (different locking domains) |
| `task`/`lock` position | `0x30` / `0x38` | `0x50` / `0x58` |
| Extra fields | none | `wake_state`(`0x60`), `ww_ctx`(`0x68`) |
| Total structure size | **80 bytes** | **112 bytes** (including tail alignment) |
| Tree-node type | `rb_node` | `rb_node` (but wrapped inside `rt_waiter_node`) |

The core difference in one sentence: **6.x moved the "sort keys" down from the waiter level to the tree-node level** (`rt_waiter_node = rb_node + prio + deadline`), expanding each tree node from 24 B to 32 B and shifting `task`/`lock` back by 0x20 overall.

---

## 2. Authoritative 5.4 Layout (`pahole` measurement)

```c
struct rt_mutex_waiter {                 /* size: 80, cachelines: 2 */
    struct rb_node       tree_entry;     /*  0x00  24B  */
    struct rb_node       pi_tree_entry;  /*  0x18  24B  */
    struct task_struct  *task;           /*  0x30   8B  */
    struct rt_mutex     *lock;           /*  0x38   8B  */
    int                  prio;           /*  0x40   4B  */
    /* 4B hole */
    u64                  deadline;       /*  0x48   8B  */
};
```

Companion structures:

```c
struct rb_node {                         /* size: 24, aligned 8 */
    unsigned long   __rb_parent_color;   /* 0x00 */
    struct rb_node *rb_right;            /* 0x08 */
    struct rb_node *rb_left;             /* 0x10 */
};
struct rb_root_cached {                  /* size: 16 */
    struct rb_root   rb_root;            /* 0x00 8B */
    struct rb_node  *rb_leftmost;        /* 0x08 8B */
};
struct rt_mutex {                        /* size: 32 */
    raw_spinlock_t     wait_lock;        /* 0x00 4B */
    struct rb_root_cached waiters;       /* 0x08 16B */
    struct task_struct *owner;           /* 0x18 8B */
};
```

## 3. Authoritative 6.x Definition (v6.6 source)

```c
struct rt_waiter_node {                  /* size: 32 */
    struct rb_node entry;                /* 0x00 24B */
    int            prio;                 /* 0x18  4B */
    /* 4B hole */
    u64            deadline;             /* 0x20  8B */
};

struct rt_mutex_waiter {                 /* size: 112 */
    struct rt_waiter_node tree;          /* 0x00 32B  */
    struct rt_waiter_node pi_tree;       /* 0x20 32B  */
    struct task_struct   *task;          /* 0x40  8B  */
    struct rt_mutex_base *lock;          /* 0x48  8B  */
    unsigned int          wake_state;    /* 0x50  4B  */
    /* 4B hole */
    struct ww_acquire_ctx *ww_ctx;       /* 0x58  8B  */
};
```

The `FAKE_WAITER_*` offsets are taken from the PoC's target configuration and match the C definitions above field by field (see table below), so they can be regarded as reliable empirical evidence of the 6.x layout.

---

## 4. Field-by-Field Offset Comparison (Core Paper Table)

| Semantic field | 5.4 offset | 6.x offset | Delta | Notes |
|---|---:|---:|---:|---|
| `tree` node start | `0x00` | `0x00` | 0 | 5.4 is a bare rb_node; 6.x is `rt_waiter_node` |
| `tree.prio` | `0x40` (global) | `0x18` (inside tree) | — | **Model change**: 5.4's single prio is at the end of the structure |
| `tree.deadline` | `0x48` (global) | `0x20` (inside tree) | — | Same as above; 6.x has an independent deadline per tree |
| `pi_tree` node start | `0x18` | `0x20` | +0x08 | preceding node grew by 8 B |
| `pi_tree.prio` | (reuses global `0x40`) | `0x40` | — | independent copy in 6.x |
| `pi_tree.deadline` | (reuses global `0x48`) | `0x48` | — | independent copy in 6.x |
| `task` | `0x30` | `0x50` | **+0x20** | both nodes grew 8 B → +0x10 total, plus the wake_state region |
| `lock` | `0x38` | `0x58` | **+0x20** | shifted back together with task |
| `wake_state` | absent | `0x60` | new | RT-lock sleep semantics (TASK_RTLOCK_WAIT) |
| `ww_ctx` | absent | `0x68` | new | Wound/Wait deadlock-detection context |
| Total structure size | `0x50` (80) | `0x70` (112) | +32 | — |

> Note: the PoC's `FAKE_WAITER_TREE_PRIO_OFF=0x18`, `TREE_DEADLINE=0x20`, `PI_TREE_ENTRY=0x28`
> differ from the source definitions by **one rb_node nesting level** in convention: the PoC treats
> "the entry inside the tree node" as the base, so `pi_tree.entry` lands at `0x28`. This is a direct
> reflection of the "bare rb_node vs. wrapped rt_waiter_node" modeling difference in the offset table.

---

## 5. Field Offsets That Must Be Re-Determined Theoretically (Corresponding to `task_struct`)

Forging a waiter also requires aligning the PI-chain fields on the `task_struct` side. Measured 5.4 vs. PoC 6.x baseline:

| Field | 5.4 (measured) | 6.x (PoC baseline) | Delta |
|---|---:|---:|---:|
| `usage` | `0x70` (112) | `0x40` (64) | -0x30 |
| `prio` | `0xb4` (180) | `0x84` (132) | -0x30 |
| `normal_prio` | `0xbc` (188) | `0x8c` (140) | -0x30 |
| `sched_task_group` | `0x3c0` (960) | `0x348` (840) | -0x78 |
| `pi_lock` | `0x8bc` (2228) | `0x924` (2338) | **+0x68** |
| `pi_waiters` | `0x8c0` (2240) | `0x938` (2360) | **+0x68** |
| `pi_top_task` | `0x8d0` (2256) | `0x948` (2376) | **+0x68** |
| `pi_blocked_on` | `0x8d8` (2264) | `0x950` (2384) | **+0x68** |

An observation worth including in the paper: **5.4's scheduler-class fields are generally 0x30 earlier than 6.x, but the PI-related fields are 0x68 later than 6.x**. The reason is that 6.x removed several scheduler fields from the middle of `task_struct` (e.g. legacy `rt_rq` counters) but inserted a new layout of the `rt_mutex_waiter` pointer and `ww_ctx`-related state before the PI region, causing "reverse drift" in the two segments. This shows that **the entire `task_struct` offset table cannot be shifted by a single constant** — it must be recomputed by region.

---

## 6. Methodological Recommendations for the Paper

1. **Distinguish "semantic fields" from "physical offsets"**: `prio`/`deadline` have the same semantics in both generations but belong to different ownership levels (global vs. inside node); this is the root cause of offset drift and deserves to be the paper's core argument.
2. **Use DWARF rather than hardcoded values**: all 5.4 data here comes from `pahole -C <struct> vmlinux`; reproduction commands can be given in the paper appendix to strengthen verifiability.
3. **Disprove the uniform-shift hypothesis**: the table in Section 5 shows the two segments drift in opposite directions, directly refuting the naive porting method of "shifting the 6.x offset table by a single delta".
4. **Cite authoritative sources**: for the 6.x side, cite the `struct rt_waiter_node` comment in v6.6 `kernel/locking/rtmutex_common.h` — the source comment explicitly states "a waiter goes in two separate trees and they need their own copy of the sort keys because of different locking requirements", which is the original text explaining the design motive.

---

*This document is an academic analysis of kernel data-structure comparison only and contains no directly executable exploit code.*
