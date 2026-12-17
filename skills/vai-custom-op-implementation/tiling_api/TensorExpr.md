<!--
Copyright (C) 2026, Advanced Micro Devices, Inc. All rights reserved.
SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
-->

```
RUN: %mdtest %s
>>> import tensor_expr

```

# tensor_expr.TensorExpr Class

The `TensorExpr` class is a base class for tensor expressions in the tensor_expr language. It provides various methods for manipulating tensor shapes, dimensions, and operations.

## Overview

A `TensorExpr` object represents a tensor expression that can be used to perform operations such as tiling.


## Creating a TensorExpr

You can create a `TensorExpr` by using the `TensorVar` class, which is a subclass of `TensorExpr`.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> print(repr(var))
<tensor_expr.TensorVar {4, 8}>

```

## Getting Shape and Size

You can retrieve the shape and size of a `TensorExpr`.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> print(var.getShape())
[4, 8]
>>> print(var.getSize())
32

```

## Querying a single dimension

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> var.dimSize(0)
4
>>> var.dimSize(1)
8

```

## Normalizing dimension indices

`normalizeIndex` resolves negative dimension indices against the rank of the tensor.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> var.normalizeIndex(0)
0
>>> var.normalizeIndex(-1)
1

```

## String representations

`to_string()` returns a compact one-line description of the expression; `toLoopString()` returns the matching loop traversal.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> var.to_string()
'{4, 8}'
>>> tiled = var.TileBy(0, 2)
>>> tiled.to_string()
'{4, 8}@[0 => (2/2/2)]'
>>> print(tiled.toLoopString())
for i = 0 .. 2 {
  access[2*i : 2*i + 2, :]
}

```

## Retrieving a single explicit location

When a `TensorVar` is constructed with exactly one explicit `Location`, `getSingleLocation()` returns it.

```py
>>> loc = tensor_expr.Location(0, 0, 0x100)
>>> var = tensor_expr.TensorVar.make([loc], [4, 8])
>>> print(repr(var.getSingleLocation()))
<tensor_expr.Location([0, 0, 256])>

```

## Padding a TensorExpr
You can pad a dimension to a given length by adding elements with unspecified
values to the end of the dimension:

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> padded = var.RightPadTo(index=1, length=10)
>>> print(padded.getShape())
[4, 10]

```


## Slicing a TensorExpr

You can slice a `TensorExpr` along specified dimensions.

To remove the last two elements from the second dimension:
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> sliced = var.Slice(index=1, offset=0, length=6)
>>> print(sliced.getShape())
[4, 6]

```

To remove the first two elements from the second dimension:
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> sliced = var.Slice(index=1, offset=2, length=6)
>>> print(sliced.getShape())
[4, 6]

```

Dimensions of size `1` are omitted after slicing. For example, this allows
to return the first column:
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> sliced = var.Slice(index=0, offset=0, length=1)
>>> print(sliced.getShape())
[8]

```

You can extract a rectangular subspace by slicing multiple dimensions in a single call:

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> sliced = var.Slice({0: tensor_expr.DimensionSliceValue(offset=1, length=2),
...                     1: tensor_expr.DimensionSliceValue(offset=2, length=5)})
>>> print(sliced.getShape())
[2, 5]

```

## Pythonic slicing with []

You can also use the Python subscript operator to slice, which internally dispatches to `Slice(...)`.

Select a single row (dimension 0) by index (dimension of size `1` is omitted):
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> print(var[1].getShape())
[8]

```

Slice a later dimension using a range:
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> print(var[:, 2:5].getShape())
[4, 3]

```

Mix integer index and slice across multiple dimensions:
```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> print(var[1, 2:5].getShape())
[3]

```

Use ellipsis together with a constant index in a 3D tensor:
```py
>>> var3d = tensor_expr.TensorVar.make(shape=[3, 4, 5])
>>> print(var3d[..., 2].getShape())
[3, 4]

```

Notes:
- Steps other than 1 (e.g., `::2`) are not supported and raise a `ValueError`.
- `None` (newaxis) is not supported and raises a `TypeError`.

## Tiling a TensorExpr

You can tile a `TensorExpr` along a specified dimension.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> tiled = var.TileBy(0, 2)
>>> print(repr(tiled))
<tensor_expr.TensorExpr {4, 8}@[0 => (2/2/2)]
for i = 0 .. 2 {
  access[2*i : 2*i + 2, :]
}
>

```

`TileBy` also accepts a list with one tile length per dimension. Each dimension is tiled with the corresponding tile size in a single call.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> tiled = var.TileBy([2, 4])
>>> tiled.getShape()
[2, 2, 2, 4]

```

Its dual `TileTo` accepts a list with one tile count per dimension.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> tiled = var.TileTo([2, 4])
>>> tiled.getShape()
[2, 4, 2, 2]

```

### The general `Tile` method

`Tile(index, stride, tileLen, numTiles)` is the general tiling construct on
`TensorExpr`. It splits a dimension into overlapping, contiguous, or gapped
tiles depending on the relationship between `stride` and `tileLen`:

- `stride == tileLen`: contiguous tiling (equivalent to `TileBy`)
- `stride < tileLen`: overlapping tiles
- `stride > tileLen`: gapped tiles (elements between tiles are skipped)

The result has one additional dimension (the tile count) added as the
outermost dimension.

#### `Tile` is equivalent to `TileBy` when `stride == tileLen`

```py
>>> var = tensor_expr.TensorVar.make(shape=[256])
>>> tile_by = var.TileBy(0, 64)
>>> tile_gen = var.Tile(index=0, stride=64, tileLen=64, numTiles=4)
>>> tile_by.getShape() == tile_gen.getShape()
True
>>> tile_by.getShape()
[4, 64]
>>> print(repr(tile_by))
<tensor_expr.TensorExpr {256}@[0 => (64/64/4)]
for i = 0 .. 4 {
  access[64*i : 64*i + 64]
}
>
>>> print(repr(tile_gen))
<tensor_expr.TensorExpr {256}@[0 => (64/64/4)]
for i = 0 .. 4 {
  access[64*i : 64*i + 64]
}
>

```

#### Overlapping tiles (`stride < tileLen`)

When `stride < tileLen`, tiles overlap. Each tile reads `tileLen` elements,
but the starting offset advances by only `stride` elements.

```py
>>> var = tensor_expr.TensorVar.make(shape=[256])
>>> tiled = var.Tile(index=0, stride=32, tileLen=64, numTiles=7)
>>> tiled.getShape()
[7, 64]
>>> print(repr(tiled))
<tensor_expr.TensorExpr {256}@[0 => (32/64/7)]
for i = 0 .. 7 {
  access[32*i : 32*i + 64]
}
>

```

The string representation `(32/64/7)` means stride=32, tileLen=64, numTiles=7.

#### `Tile` on a 2D tensor

Tiling operates on a single dimension. The other dimensions remain unchanged.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 64])
>>> tiled = var.Tile(index=1, stride=16, tileLen=32, numTiles=3)
>>> tiled.getShape()
[3, 4, 32]

```

#### `Tile` after `Reshape`

`Tile` can be composed with `Reshape` to flatten a multi-dimensional tensor
before tiling.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 64])
>>> reshaped = var.Reshape([256])
>>> tiled = reshaped.Tile(index=0, stride=32, tileLen=64, numTiles=7)
>>> tiled.getShape()
[7, 64]
>>> print(repr(tiled))
<tensor_expr.TensorExpr ({4, 64} as {256})@[0 => (32/64/7)]
for i = 0 .. 7 {
  access[32*i : 32*i + 64]
}
>

```

#### Gapped tiles (`stride > tileLen`)

When `stride > tileLen`, there are gaps between tiles. Elements between
consecutive tiles are not covered.

```py
>>> var = tensor_expr.TensorVar.make(shape=[256])
>>> tiled = var.Tile(index=0, stride=64, tileLen=32, numTiles=4)
>>> tiled.getShape()
[4, 32]
>>> print(repr(tiled))
<tensor_expr.TensorExpr {256}@[0 => (64/32/4)]
for i = 0 .. 4 {
  access[64*i : 64*i + 32]
}
>

```

#### `Tile` preserves base variable

The base variable is preserved through the `Tile` operation.

```py
>>> loc = tensor_expr.Location(0, 0, 0)
>>> var = tensor_expr.TensorVar.make([loc], [128])
>>> tiled = var.Tile(index=0, stride=16, tileLen=32, numTiles=4)
>>> tiled.getBaseVar().getShape()
[128]
>>> tiled.getLocations()
[<tensor_expr.Location([0, 0, 0])>]

```

#### `Tile` with `numTiles=1` produces a single tile

```py
>>> var = tensor_expr.TensorVar.make(shape=[100])
>>> tiled = var.Tile(index=0, stride=50, tileLen=100, numTiles=1)
>>> tiled.getShape()
[1, 100]

```

When `numTiles=1`, the outer tiling dimension is size 1 and is preserved
in the shape.

#### Chaining `Tile` with other operations

`Tile` can be combined with `Slice`, `Reshape`, and other operations.

```py
>>> var = tensor_expr.TensorVar.make(shape=[8, 32])
>>> reshaped = var.Reshape([256])
>>> tiled = reshaped.Tile(index=0, stride=64, tileLen=64, numTiles=4)
>>> tiled.getShape()
[4, 64]
>>> # Slice the first two tiles
>>> sliced = tiled.Slice(index=0, offset=0, length=2)
>>> sliced.getShape()
[2, 64]

```

#### `TileTo` is equivalent to `Tile` with computed `tileLen`

`TileTo(index, numTiles)` computes `tileLen = ceil(dimSize / numTiles)`
and sets `stride = tileLen`.

```py
>>> var = tensor_expr.TensorVar.make(shape=[200])
>>> tile_to = var.TileTo(0, 4)
>>> tile_to.getShape()
[4, 50]
>>> tile_gen = var.Tile(index=0, stride=50, tileLen=50, numTiles=4)
>>> tile_gen.getShape()
[4, 50]

```

#### `Tile` with non-divisible dimensions

When the dimension size is not evenly divisible by the stride, the last
tile may extend beyond the tensor boundary (with implicit padding).

```py
>>> var = tensor_expr.TensorVar.make(shape=[100])
>>> tiled = var.Tile(index=0, stride=30, tileLen=40, numTiles=3)
>>> tiled.getShape()
[3, 40]
>>> print(repr(tiled))
<tensor_expr.TensorExpr {100}@[0 => (30/40/3)]
for i = 0 .. 3 {
  access[30*i : 30*i + 40]
}
>

```

## Reshaping a TensorExpr

You can reshape a `TensorExpr` to a new shape.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> reshaped = var.Reshape([2, 16])
>>> print(repr(reshaped))
<tensor_expr.TensorExpr ({4, 8} as {2, 16})
access[:, :]
>

```

## Transposing a TensorExpr

You can transpose a `TensorExpr` by specifying a permutation of dimensions.

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> transposed = var.Transpose([1, 0])
>>> print(repr(transposed))
<tensor_expr.TensorExpr ({4, 8})<1, 0>
for i = 0 .. 8 {
  access[:, i]
}
>

```

`TransposeOuter` permutes only the leading dimensions of the expression; remaining inner dimensions stay in place. On a 3-D tensor, passing a 2-element permutation reorders the two outer dimensions:

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8, 16])
>>> transposed = var.TransposeOuter([1, 0])
>>> transposed.getShape()
[8, 4, 16]

```

## Repeating a TensorExpr

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> repeated = var.Repeat(2)
>>> print(repr(repeated))
<tensor_expr.TensorExpr {4, 8} x {2}
for i = 0 .. 2 {
  access[:, :]
}
>

```

## Squashing a TensorExpr

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> squashed = var.Squash()
>>> print(repr(squashed))
<tensor_expr.TensorExpr ({4, 8} as {32})
access[:]
>

```

## Distribute TensorExprs

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> dist = var.SpatialDistribute(dimension=1, tileCount=4)
>>> print(dist)
[<tensor_expr.TensorExpr {4, 8}[:,0|2]
access[:, 0 : 0 + 2]
>, <tensor_expr.TensorExpr {4, 8}[:,2|2]
access[:, 2 : 2 + 2]
>, <tensor_expr.TensorExpr {4, 8}[:,4|2]
access[:, 4 : 4 + 2]
>, <tensor_expr.TensorExpr {4, 8}[:,6|2]
access[:, 6 : 6 + 2]
>]

```

### Distribute TensorExprs (2D)

```py
>>> var = tensor_expr.TensorVar.make(shape=[4, 8])
>>> dist = var.SpatialDistribute2D(dimA=0, dimB=1, tileACount=4, tileBCount=4)
>>> print(dist)
[[<tensor_expr.TensorExpr {4, 8}[0,0|2]
access[0, 0 : 0 + 2]
>, <tensor_expr.TensorExpr {4, 8}[0,2|2]
access[0, 2 : 2 + 2]
>, <tensor_expr.TensorExpr {4, 8}[0,4|2]
access[0, 4 : 4 + 2]
>, <tensor_expr.TensorExpr {4, 8}[0,6|2]
access[0, 6 : 6 + 2]
>], [<tensor_expr.TensorExpr {4, 8}[1,0|2]
access[1, 0 : 0 + 2]
>, <tensor_expr.TensorExpr {4, 8}[1,2|2]
access[1, 2 : 2 + 2]
>, <tensor_expr.TensorExpr {4, 8}[1,4|2]
access[1, 4 : 4 + 2]
>, <tensor_expr.TensorExpr {4, 8}[1,6|2]
access[1, 6 : 6 + 2]
>], [<tensor_expr.TensorExpr {4, 8}[2,0|2]
access[2, 0 : 0 + 2]
>, <tensor_expr.TensorExpr {4, 8}[2,2|2]
access[2, 2 : 2 + 2]
>, <tensor_expr.TensorExpr {4, 8}[2,4|2]
access[2, 4 : 4 + 2]
>, <tensor_expr.TensorExpr {4, 8}[2,6|2]
access[2, 6 : 6 + 2]
>], [<tensor_expr.TensorExpr {4, 8}[3,0|2]
access[3, 0 : 0 + 2]
>, <tensor_expr.TensorExpr {4, 8}[3,2|2]
access[3, 2 : 2 + 2]
>, <tensor_expr.TensorExpr {4, 8}[3,4|2]
access[3, 4 : 4 + 2]
>, <tensor_expr.TensorExpr {4, 8}[3,6|2]
access[3, 6 : 6 + 2]
>]]

```
