import { requireAdminPage } from '../lib/adminSession';
import AdminWorkspace from './admin/AdminWorkspace';
import '../../app/back-office/admin.css';

export default async function AdminLayout({ children }) {
  const identity = await requireAdminPage();
  return <AdminWorkspace identity={identity}>{children}</AdminWorkspace>;
}
