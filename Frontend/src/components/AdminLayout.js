import { requireAdminPage } from '../lib/adminSession';
import { isUiPreview } from '../lib/uiPreview';
import AdminWorkspace from './admin/AdminWorkspace';
import '../../app/back-office/admin.css';

export default async function AdminLayout({ children }) {
  const preview = isUiPreview();
  const identity = preview ? { username: 'Preview administrator' } : await requireAdminPage();
  return <AdminWorkspace preview={preview} identity={identity}>{children}</AdminWorkspace>;
}
