import React, { useState } from "react";
import { promptReason } from "../../../shared/dialogs";
import { Link, useParams } from "react-router-dom";
import { api, money, dateTime, errorText } from "../../../shared/api";
import { Loading, ErrorBox, Empty, Badge, Pager } from "../../../shared/ui";
import useRemote from "../hooks/useRemote";
import VnpayPaymentPanel from "../../../shared/VnpayPaymentPanel";
export function OrderPage() {
  const { id } = useParams(),
    [page, setPage] = useState(1),
    [revision, setRevision] = useState(0),
    [actionError, setActionError] = useState(""),
    [busy, setBusy] = useState(false),
    remote = useRemote(
      id ? `my-orders/${id}/` : `my-orders/?page=${page}`,
      revision,
    );
  const o = id ? remote.data : null;
  return (
    <main className="content-width account-page">
      <span className="eyebrow">TÀI KHOẢN / ĐƠN HÀNG</span>
      {id && (
        <Link to="/orders" className="back-link">
          ← Đơn hàng của tôi
        </Link>
      )}
      <h1>{o ? o.code : "Đơn hàng của tôi"}</h1>
      <ErrorBox error={remote.error || actionError} />
      {remote.loading ? (
        <Loading />
      ) : o ? (
        <>
          <div className="panel">
            <div className="order-meta">
              <Badge>{o.status}</Badge>
              <Badge>{o.payment_status}</Badge>
              <span>{dateTime(o.created_at)}</span>
              <span>{o.store_name}</span>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Sản phẩm</th>
                  <th>Số lượng</th>
                  <th>Đơn giá</th>
                  <th>Thành tiền</th>
                </tr>
              </thead>
              <tbody>
                {o.items.map((i) => (
                  <tr key={i.id}>
                    <td>
                      {i.name}
                      <small className="fine"> · {i.sku}</small>
                    </td>
                    <td>{i.quantity}</td>
                    <td>{money(i.unit_price)}</td>
                    <td>{money(i.line_total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {o.coupon_code && (
              <p className="subtle">
                Tiền hàng: {money(o.subtotal)} · Mã {o.coupon_code}: −
                {money(o.discount_total)}
              </p>
            )}
            <p className="print-total">Tổng cộng: {money(o.grand_total)}</p>
            <p className="subtle">
              {o.recipient_name} · {o.phone}
              <br />
              {o.address}
            </p>
            {o.status === "PENDING" && (
              <button
                disabled={busy}
                onClick={async () => {
                  const reason = await promptReason("Lý do hủy đơn:");
                  if (!reason) return;
                  setBusy(true);
                  try {
                    await api(`my-orders/${o.id}/cancel/`, {
                      method: "POST",
                      body: { reason },
                    });
                    setRevision((r) => r + 1);
                  } catch (e) {
                    setActionError(errorText(e));
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Hủy đơn đang chờ
              </button>
            )}
          </div>
          {o.payment_method === "VNPAY_SANDBOX" && (
            <VnpayPaymentPanel
              key={o.id}
              order={o}
              onChange={() => setRevision((r) => r + 1)}
            />
          )}
          <section className="panel order-timeline">
            <h3>Tiến trình</h3>
            {o.history.map((h) => (
              <p key={h.id}>
                <Badge>{h.status}</Badge> {dateTime(h.created_at)}{" "}
                <span className="subtle">{h.reason}</span>
              </p>
            ))}
          </section>
        </>
      ) : remote.data?.results?.length ? (
        <div className="panel">
          <table>
            <thead>
              <tr>
                <th>Mã đơn</th>
                <th>Ngày đặt</th>
                <th>Trạng thái</th>
                <th>Tổng tiền</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {remote.data.results.map((o) => (
                <tr key={o.id}>
                  <td>{o.code}</td>
                  <td>{dateTime(o.created_at)}</td>
                  <td>
                    <Badge>{o.status}</Badge>
                  </td>
                  <td>{money(o.grand_total)}</td>
                  <td>
                    <Link to={"/orders/" + o.id}>Xem chi tiết →</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <Pager page={page} setPage={setPage} count={remote.data.count} />
        </div>
      ) : (
        !remote.error && <Empty text="Bạn chưa có đơn hàng nào." />
      )}
    </main>
  );
}
