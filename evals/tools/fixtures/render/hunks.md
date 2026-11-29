# Hunk index (6 hunks in 5 files)

- `src/a.ts`: h1 @10(+2/-1), h2 @41(+1/-1)
- `img/logo.png` [binary]: h5 @0(+0/-0)
- `new/name.ts` [renamed]: h6 @0(+0/-0)
- `src/new.ts` [added]: h3 @1(+2/-0)
- `package-lock.json` [added, likely-generated]: h4 @1(+2/-0)

# Hunks


## FILE src/a.ts

### h1 — @@ -10,3 +10,4 @@ function demo() {
```diff
 const a = 1;
-const b = 2;
+const b = 3;
+const c = 4;
 export { a, b, c };
```

### h2 — @@ -40,2 +41,2 @@ function other() {
```diff
-return 1;
+return 2;
```


## FILE img/logo.png (binary)

### h5 — (binary file)


## FILE new/name.ts (renamed from old/name.ts)

### h6 — (renamed, no content change)


## FILE src/new.ts (added)

### h3 — @@ -0,0 +1,2 @@
```diff
+export const x = 1;
+export const y = 2;
\ No newline at end of file
```


## FILE package-lock.json (added)

### h4 — @@ -0,0 +1,2 @@
```diff
+{"name": "x"}
+{"lock": true}
```
