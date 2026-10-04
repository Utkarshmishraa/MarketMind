'use client';

import { useEffect, useMemo, useState } from 'react';

import DataState from '@/components/sections/DataState';
import PageFrame from '@/components/sections/PageFrame';
import {
  createFinanceAccount,
  getFinanceAccounts,
  getFinanceForecast,
  getFinanceTransactions,
  runSalaryCredit,
} from '@/lib/api-client';

function nowIso() {
  return new Date().toISOString();
}

export default function FinancePage() {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [accounts, setAccounts] = useState([]);
  const [transactions, setTransactions] = useState([]);
  const [forecast, setForecast] = useState(null);
  const [salaryResult, setSalaryResult] = useState(null);
  const [lastUpdated, setLastUpdated] = useState(null);

  const [newAccount, setNewAccount] = useState({ name: '', bankName: '', openingBalance: '0' });
  const [salaryAmount, setSalaryAmount] = useState('50000');

  const loadAll = async () => {
    try {
      setError('');
      setLoading(true);
      const accountsData = await getFinanceAccounts();
      const accountList = accountsData.items || [];
      setAccounts(accountList);
      const selectedId = accountList[0]?.id;
      const [txnData, forecastData] = await Promise.all([
        getFinanceTransactions(selectedId),
        getFinanceForecast(),
      ]);
      setTransactions(txnData.items || []);
      setForecast(forecastData);
      setLastUpdated(new Date());
    } catch {
      setError('Finance module live data is unavailable.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const totals = useMemo(() => {
    const totalBalance = accounts.reduce((acc, item) => acc + Number(item.currentBalance || 0), 0);
    const income = transactions.filter((t) => t.type === 'income').reduce((acc, t) => acc + Number(t.amount || 0), 0);
    const expense = transactions.filter((t) => t.type === 'expense').reduce((acc, t) => acc + Number(t.amount || 0), 0);
    return { totalBalance, income, expense };
  }, [accounts, transactions]);

  const onCreateAccount = async () => {
    if (!newAccount.name || !newAccount.bankName) return;
    await createFinanceAccount({
      name: newAccount.name,
      bankName: newAccount.bankName,
      openingBalance: Number(newAccount.openingBalance || 0),
      currency: 'INR',
    });
    setNewAccount({ name: '', bankName: '', openingBalance: '0' });
    await loadAll();
  };

  const onSalaryCredit = async () => {
    const accountId = accounts[0]?.id;
    if (!accountId) return;
    const data = await runSalaryCredit({
      accountId,
      amount: Number(salaryAmount || 0),
      postedAt: nowIso(),
      note: 'I got paid flow',
    });
    setSalaryResult(data);
    await loadAll();
  };

  return (
    <PageFrame
      title="Finance"
      lastUpdated={lastUpdated}
      onRefresh={loadAll}
    >
      <section className="metric-grid">
        <article className="metric-card green-soft">
          <div className="metric-label">Accounts</div>
          <div className="metric-value">{accounts.length}</div>
        </article>
        <article className="metric-card green">
          <div className="metric-label">Total Balance</div>
          <div className="metric-value">INR {totals.totalBalance.toFixed(2)}</div>
        </article>
        <article className="metric-card green-soft">
          <div className="metric-label">Income Logged</div>
          <div className="metric-value">INR {totals.income.toFixed(2)}</div>
        </article>
        <article className="metric-card red">
          <div className="metric-label">Expense Logged</div>
          <div className="metric-value">INR {totals.expense.toFixed(2)}</div>
        </article>
      </section>

      <DataState loading={loading} error={error} rowCount={accounts.length + transactions.length} />

      <section className="table-panel" style={{ marginTop: 16 }}>
        <h3>Create Account</h3>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr auto', gap: 8 }}>
          <input value={newAccount.name} onChange={(e) => setNewAccount((p) => ({ ...p, name: e.target.value }))} placeholder="Account name" />
          <input value={newAccount.bankName} onChange={(e) => setNewAccount((p) => ({ ...p, bankName: e.target.value }))} placeholder="Bank name" />
          <input value={newAccount.openingBalance} onChange={(e) => setNewAccount((p) => ({ ...p, openingBalance: e.target.value }))} placeholder="Opening balance" />
          <button className="primary-btn" onClick={onCreateAccount}>Add</button>
        </div>
      </section>

      <section className="table-panel" style={{ marginTop: 16 }}>
        <h3>I got paid</h3>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr auto', gap: 8, alignItems: 'center' }}>
          <input value={salaryAmount} onChange={(e) => setSalaryAmount(e.target.value)} placeholder="Salary amount" />
          <button className="primary-btn" onClick={onSalaryCredit}>Run Allocation</button>
        </div>

        {salaryResult && (
          <div style={{ marginTop: 12 }}>
            <div><strong>AI Summary:</strong> {salaryResult.explanationCard?.summary || '-'}</div>
            <table className="data-table" style={{ marginTop: 8 }}>
              <thead>
                <tr>
                  <th>Bucket</th>
                  <th>Amount</th>
                  <th>Ratio</th>
                </tr>
              </thead>
              <tbody>
                {(salaryResult.buckets || []).map((b) => (
                  <tr key={b.bucket}>
                    <td>{b.bucket}</td>
                    <td>INR {Number(b.amount || 0).toFixed(2)}</td>
                    <td>{Math.round(Number(b.ratio || 0) * 100)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {accounts.length > 0 && (
        <section className="table-panel" style={{ marginTop: 16 }}>
          <h3>Accounts</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Bank</th>
                <th>Balance</th>
                <th>Currency</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((acc) => (
                <tr key={acc.id}>
                  <td>{acc.name}</td>
                  <td>{acc.bankName}</td>
                  <td>{Number(acc.currentBalance || 0).toFixed(2)}</td>
                  <td>{acc.currency}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      {forecast?.accounts?.length > 0 && (
        <section className="table-panel" style={{ marginTop: 16 }}>
          <h3>Forecast (14 days)</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th>Account</th>
                <th>First Day</th>
                <th>Last Day</th>
              </tr>
            </thead>
            <tbody>
              {forecast.accounts.map((acc) => {
                const first = acc.points?.[0]?.projectedBalance ?? 0;
                const last = acc.points?.[acc.points.length - 1]?.projectedBalance ?? 0;
                return (
                  <tr key={acc.accountId}>
                    <td>{acc.accountId}</td>
                    <td>{Number(first).toFixed(2)}</td>
                    <td>{Number(last).toFixed(2)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div style={{ marginTop: 8 }}>
            <strong>AI Explanation:</strong> {forecast.explanationCard?.summary || '-'}
          </div>
        </section>
      )}
    </PageFrame>
  );
}
