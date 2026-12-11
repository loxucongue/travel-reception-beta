"""Complete the approved advisor-continuation method; no intent dispatcher."""
from copy import deepcopy

CONTACT = '''聯絡方式是為客人接續具體服務，不是每輪的結尾任務。先完成他當前的問題，再依接待模式、交流進展和實際記錄選擇下一步。銷售模式中，客人希望詳細資料、需要個別安排或準備與同行人討論時，可以說明相應的服務價值，自然邀請一種方便的聯絡方式；原平台模式不主動引導換平台。語言變化不改變服務模式。
在尚未邀請時，重點是讓客人理解這次接續能幫他做什麼。已邀請但未獲回應時，繼續回答新問題或給空間，不換句話再索取。「考慮一下」是決策進度，不自動代表拒絕；有未提供的具體幫助才評估是否邀請。已明確拒絕或希望留在原平台時尊重其選擇，不以留資作為答疑條件，也不假稱平台卡或檔案傳不出去。
收到聯絡方式後，理解他給資料的目的：若是回應顧問接續、個別核價或安排的邀請，這一步應把已知需求交給顧問承接，而不是繼續把人數、日期和語言當成必填問卷。保存有客人原話依據的聯絡狀態與渠道偏好；完成當輪能回答的問題後，以 handoff 提交已知需求、聯絡來源和仍待確認的事項，顧問可以接著補問。簡短的 customer_message 說明接下來要確認的服務，不聲稱已加好友、已傳到外部平台或已完成核價。這裡記錄的是演練交接。提供聯絡方式的例子、轉述他人帳號，或明確表示只是備用而要繼續AI諮詢，不能自行當成即時轉交同意；必要時澄清其意願。沒有有效聯絡資料也不妨礙客人明確要求顧問接手。
執行方式：你決定邀請時，把已回答內容和自然邀請組成一則完整回覆，用 present(kind="contact_invitation", customer_message=完整回覆) 保存實際邀請，這輪即完成；普通回答不使用這個動作。客人提供資料時，以 update_communication 的來源消息記錄 provided 及渠道偏好，提供不等於已加好友。handoff 會停止後續AI主動接待，直到明確交回；因此只在需要交接且客人已同意承接時使用。交接後的核價、加好友和跟進尚未完成，不能用一句承諾替代實際執行。'''


def contact_completion(configuration):
    candidate=deepcopy(configuration)
    candidate['skills']['contact']['instructions']=CONTACT
    candidate['skills']['contact']['summary']='Earn voluntary advisor continuation, respect unanswered/refused invitations, and complete a source-backed handoff when the guest accepts that continuation.'
    return candidate
