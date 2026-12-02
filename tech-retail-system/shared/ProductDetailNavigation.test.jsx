import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { Link, MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import ProductDetail from "../fe/src/pages/ProductDetail";
import { api } from "./api";

vi.mock("./api", async (original) => ({ ...(await original()), api: vi.fn() }));
vi.mock("./session", () => ({ useSession: () => ({ user: null }) }));
vi.mock("../fe/src/features/cart/CartContext", () => ({
  useCart: () => ({ add: vi.fn() }),
}));
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let container, root, scroll;
const product = (id, slug) => ({
  id,
  slug,
  name: `Sản phẩm ${id}`,
  category_name: "Laptop",
  brand_name: "ASUS",
  images: [],
  description: "Thông tin sản phẩm",
  specifications: [],
  raw_specs: "RAM 16 GB",
  variants: [
    {
      id,
      is_active: true,
      price: "10000000",
      sku: `SKU-${id}`,
      condition: "Mới",
      warranty_months: 12,
      stock: [],
    },
  ],
});
const feedback = {
  results: [],
  count: 0,
  summary: { count: 0, questions: 0, average: null, distribution: {} },
  viewer: { can_review: false },
};
beforeEach(() => {
  container = document.createElement("div");
  document.body.append(container);
  root = createRoot(container);
  scroll = vi.spyOn(window, "scrollTo").mockImplementation(() => {});
  api.mockReset();
  api.mockImplementation(async (path) =>
    path.includes("/feedback/")
      ? feedback
      : path === "products/one/"
        ? product(1, "one")
        : product(2, "two"),
  );
});
afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
  vi.restoreAllMocks();
});
const top = { top: 0, left: 0, behavior: "instant" };
async function render() {
  await act(async () =>
    root.render(
      <MemoryRouter initialEntries={["/products/one"]}>
        <Link to="/products/two" id="next-product">
          Sản phẩm tiếp theo
        </Link>
        <Routes>
          <Route path="/products/:slug" element={<ProductDetail />} />
        </Routes>
      </MemoryRouter>,
    ),
  );
}

test("opening and switching products returns to the top and shows specifications by default", async () => {
  await render();
  expect(container.querySelector("h1").textContent).toBe("Sản phẩm 1");
  expect(scroll).toHaveBeenLastCalledWith(top);
  expect(
    container
      .querySelector("#community-tab-DETAILS")
      .getAttribute("aria-selected"),
  ).toBe("true");
  scroll.mockClear();
  await act(async () =>
    container.querySelector("#community-tab-REVIEW").click(),
  );
  expect(container.querySelector(".rating-overview")).not.toBeNull();
  expect(scroll).not.toHaveBeenCalled();
  await act(async () => container.querySelector("#next-product").click());
  expect(container.querySelector("h1").textContent).toBe("Sản phẩm 2");
  expect(scroll).toHaveBeenLastCalledWith(top);
  expect(
    container
      .querySelector("#community-tab-DETAILS")
      .getAttribute("aria-selected"),
  ).toBe("true");
  expect(container.querySelector(".rating-overview")).toBeNull();
});

test("async product loading also resets scrolling when the product becomes visible", async () => {
  let finish;
  api.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  await render();
  expect(container.querySelector("h1")).toBeNull();
  scroll.mockClear();
  await act(async () => finish(product(1, "one")));
  expect(container.querySelector("h1").textContent).toBe("Sản phẩm 1");
  expect(scroll).toHaveBeenLastCalledWith(top);
});
