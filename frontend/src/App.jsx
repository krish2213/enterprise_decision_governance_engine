import { useState } from 'react'
import UploadStep from './components/UploadStep'
import ClientInputStep from './components/ClientInputStep'
import ExecutionDashboard from './components/ExecutionDashboard'
import ResultsDashboard from './components/ResultsDashboard'
import { ToastContainer, useToast } from './components/Toast'

export default function App() {
  const [step, setStep] = useState(1)
  const [orgName, setOrgName] = useState('')
  const [principalCompanyName, setPrincipalCompanyName] = useState('') // ← Add this
  const [pipelineOutput, setPipelineOutput] = useState(null)
  const [isFailed, setIsFailed] = useState(false)
  const { toasts, addToast, removeToast } = useToast()

  const handlePipelineComplete = (output, failed = false) => {
    setPipelineOutput(output)
    setIsFailed(failed)
    setStep(4)
  }

  return (
    <>
      <ToastContainer toasts={toasts} removeToast={removeToast} />

      {step === 1 && (
        <UploadStep
          onNext={() => setStep(2)}
          addToast={addToast}
          setPrincipalCompanyName={setPrincipalCompanyName} // ← Pass this
        />
      )}
      {step === 2 && (
        <ClientInputStep
          onNext={(name) => { setOrgName(name); setStep(3) }}
          onBack={() => setStep(1)}
          addToast={addToast}
        />
      )}
      {step === 3 && (
        <ExecutionDashboard
          orgName={orgName}
          principalCompanyName={principalCompanyName} // ← Pass this
          onComplete={handlePipelineComplete}
          addToast={addToast}
        />
      )}
      {step === 4 && (
        <ResultsDashboard
          orgName={orgName}
          principalCompanyName={principalCompanyName} // ← Pass this
          pipelineOutput={pipelineOutput}
          isFailed={isFailed}
          addToast={addToast}
        />
      )}
    </>
  )
}